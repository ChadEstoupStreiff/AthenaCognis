"""App password: login, logout, password changes, signed-in devices and the request guard."""

from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from typing import Literal, TypeVar

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware

from controllers import auth, passkeys
from db import get_db
from db.models import AuthSession, utc_now
from views.settings import get_setting

router = APIRouter(tags=["Auth"])

COOKIE_NAME = "ac_session"
COOKIE_PATH = "/"
COOKIE_SAMESITE: Literal["strict"] = "strict"
# 401 body the front reads to show the login screen.
AUTH_REQUIRED = "auth_required"
# Reachable without a session: the login screen needs them.
PUBLIC_PATHS = frozenset(
    {
        "/auth/status",
        "/auth/login",
        "/auth/logout",
        "/auth/passkeys/login/options",
        "/auth/passkeys/login/verify",
    }
)
# Set by nginx (front container) to the browser address.
REAL_IP_HEADER = "x-real-ip"
DEFAULT_SESSION_DAYS = 30
MIN_SESSION_DAYS = 1
MAX_SESSION_DAYS = 365
UNKNOWN_CLIENT = "unknown"

throttle = auth.LoginThrottle()

Result = TypeVar("Result")


class PasswordBody(BaseModel):
    password: str


class EnableBody(BaseModel):
    password: str
    confirmation: str


class ChangePasswordBody(BaseModel):
    old_password: str
    new_password: str
    confirmation: str


class AuthStatusOut(BaseModel):
    enabled: bool
    authenticated: bool
    min_password_length: int
    # Registered passkeys: the sign-in screen offers them when above zero.
    passkeys: int


class AuthenticatedOut(BaseModel):
    authenticated: bool


class EnabledOut(BaseModel):
    enabled: bool


class SignedOutOut(BaseModel):
    signed_out: int


class RevokedOut(BaseModel):
    # True when the caller signed its own device out.
    current: bool


class SessionOut(BaseModel):
    id: str
    created: str
    last_seen: str
    expires: str
    user_agent: str
    ip_address: str
    current: bool


def session_policy() -> auth.SessionPolicy:
    """
    Read session lifetime settings, clamped to sane bounds

    Returns:
        auth.SessionPolicy: lifetime and sliding expiry
    """
    days = get_setting("auth_session_days", DEFAULT_SESSION_DAYS)
    if not isinstance(days, int) or isinstance(days, bool):
        days = DEFAULT_SESSION_DAYS
    days = min(max(days, MIN_SESSION_DAYS), MAX_SESSION_DAYS)
    return auth.SessionPolicy(
        lifetime=timedelta(days=days),
        sliding=get_setting("auth_session_sliding", True) is True,
    )


def client_address(request: Request) -> str:
    """
    Give the browser address (nginx header first, then the socket peer)

    Args:
        request (Request): incoming request
    Returns:
        str: IP address or "unknown"
    """
    forwarded = request.headers.get(REAL_IP_HEADER, "").strip()
    if forwarded:
        return forwarded
    return request.client.host if request.client else UNKNOWN_CLIENT


def set_session_cookie(response: Response, token: str, expires: datetime, now: datetime) -> None:
    """
    Send the session cookie (HttpOnly, SameSite=Strict)

    Args:
        response (Response): outgoing response
        token (str): session token
        expires (datetime): naive UTC expiry
        now (datetime): naive UTC now
    Returns:
        None
    """
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=max(int((expires - now).total_seconds()), 0),
        path=COOKIE_PATH,
        httponly=True,
        samesite=COOKIE_SAMESITE,
        secure=get_setting("auth_cookie_secure", False) is True,
    )


def clear_session_cookie(response: Response) -> None:
    """
    Remove the session cookie from the browser

    Args:
        response (Response): outgoing response
    Returns:
        None
    """
    response.delete_cookie(COOKIE_NAME, path=COOKIE_PATH)


def iso_utc(moment: datetime) -> str:
    """
    Format a naive UTC moment as ISO 8601 with Z

    Args:
        moment (datetime): naive UTC moment
    Returns:
        str: e.g. 2026-12-05T10:00:00Z
    """
    return f"{moment.isoformat()}Z"


def session_out(session: AuthSession, current_id: str | None) -> SessionOut:
    """
    Describe a session for the devices list

    Args:
        session (AuthSession): stored session
        current_id (str | None): session of the caller
    Returns:
        SessionOut: public fields, never the token
    """
    return SessionOut(
        id=session.id,
        created=iso_utc(session.created),
        last_seen=iso_utc(session.last_seen),
        expires=iso_utc(session.expires),
        user_agent=session.user_agent,
        ip_address=session.ip_address,
        current=session.id == current_id,
    )


def current_session_id(request: Request) -> str | None:
    """
    Find the caller's session from its cookie

    Args:
        request (Request): incoming request
    Returns:
        str | None: session id or None
    """
    with get_db() as db:
        session = auth.find_session(db, request.cookies.get(COOKIE_NAME), utc_now())
        return session.id if session else None


def to_http_error(error: auth.AuthError) -> HTTPException:
    """
    Map an authentication failure to its HTTP status

    Args:
        error (auth.AuthError): failure
    Returns:
        HTTPException: 400 rejected, 403 wrong password, 409 wrong state
    """
    statuses = {auth.PasswordRejected: 400, auth.WrongPassword: 403, auth.AuthStateError: 409}
    return HTTPException(status_code=statuses.get(type(error), 400), detail=str(error))


def guard_attempt(request: Request) -> str:
    """
    Refuse a password attempt from a client with too many recent failures

    Args:
        request (Request): incoming request
    Returns:
        str: client address
    Raises:
        HTTPException: 429 when throttled
    """
    client = client_address(request)
    if throttle.is_blocked(client, utc_now()):
        raise HTTPException(status_code=429, detail="Too many attempts. Try again later.")
    return client


def run_password_action(request: Request, action: Callable[[], Result]) -> Result:
    """
    Run an action that checks a password, throttled and with mapped errors

    Args:
        request (Request): incoming request
        action (Callable[[], Result]): action raising auth.AuthError
    Returns:
        Result: value of the action
    Raises:
        HTTPException: 429 throttled, or the mapped authentication failure
    """
    client = guard_attempt(request)
    try:
        result = action()
    except auth.WrongPassword as error:
        throttle.record_failure(client, utc_now())
        raise to_http_error(error)
    except auth.AuthError as error:
        raise to_http_error(error)
    throttle.reset(client)
    return result


def open_session_response(request: Request, response: Response) -> None:
    """
    Sign the caller in: store a session and send its cookie

    Args:
        request (Request): incoming request
        response (Response): outgoing response
    Returns:
        None
    """
    now = utc_now()
    with get_db() as db:
        token, session = auth.open_session(
            db,
            session_policy(),
            request.headers.get("user-agent", ""),
            client_address(request),
            now,
        )
        set_session_cookie(response, token, session.expires, now)


def replace_session(request: Request, response: Response) -> None:
    """
    Sign the caller in after a successful login, dropping its previous session

    Args:
        request (Request): incoming request
        response (Response): outgoing response (cookie)
    Returns:
        None
    """
    previous_id = current_session_id(request)
    if previous_id is not None:
        with get_db() as db:
            auth.revoke_session(db, previous_id)
    open_session_response(request, response)


@router.get("/auth/status")
def auth_status(request: Request) -> AuthStatusOut:
    """
    Tell whether a password is set and whether the caller is signed in

    Args:
        request (Request): incoming request
    Returns:
        AuthStatusOut: enabled, authenticated, min_password_length
    """
    with get_db() as db:
        enabled = auth.is_enabled(db)
        passkey_count = passkeys.count_passkeys(db) if enabled else 0
    authenticated = not enabled or current_session_id(request) is not None
    return AuthStatusOut(
        enabled=enabled,
        authenticated=authenticated,
        min_password_length=auth.MIN_PASSWORD_LENGTH,
        passkeys=passkey_count,
    )


@router.post("/auth/login")
def login(body: PasswordBody, request: Request, response: Response) -> AuthenticatedOut:
    """
    Sign in with the app password

    Args:
        body (PasswordBody): password
        request (Request): incoming request
        response (Response): outgoing response (cookie)
    Returns:
        AuthenticatedOut: authenticated
    Raises:
        HTTPException: 403 wrong password, 409 auth off, 429 throttled
    """

    def check() -> None:
        """
        Verify the password against the stored one

        Returns:
            None
        Raises:
            auth.AuthStateError: when auth is off
            auth.WrongPassword: when the password does not match
        """
        with get_db() as db:
            if not auth.is_enabled(db):
                raise auth.AuthStateError("Authentication is not enabled.")
            if not auth.check_password(db, body.password):
                raise auth.WrongPassword("Wrong password.")

    run_password_action(request, check)
    replace_session(request, response)
    return AuthenticatedOut(authenticated=True)


@router.post("/auth/logout")
def logout(request: Request, response: Response) -> AuthenticatedOut:
    """
    Sign the caller's device out

    Args:
        request (Request): incoming request
        response (Response): outgoing response (cookie removed)
    Returns:
        AuthenticatedOut: authenticated false
    """
    session_id = current_session_id(request)
    if session_id is not None:
        with get_db() as db:
            auth.revoke_session(db, session_id)
    clear_session_cookie(response)
    return AuthenticatedOut(authenticated=False)


@router.get("/auth/check", status_code=204)
def check_session() -> Response:
    """
    Answer 204 once the guard let the request through (nginx auth_request)

    Returns:
        Response: empty 204
    """
    return Response(status_code=204)


@router.post("/auth/enable")
def enable_auth(body: EnableBody, request: Request, response: Response) -> EnabledOut:
    """
    Set the app password and sign the caller in

    Args:
        body (EnableBody): password typed twice
        request (Request): incoming request
        response (Response): outgoing response (cookie)
    Returns:
        EnabledOut: enabled
    Raises:
        HTTPException: 400 rejected password, 409 already enabled
    """
    try:
        with get_db() as db:
            auth.enable(db, body.password, body.confirmation, utc_now())
    except auth.AuthError as error:
        raise to_http_error(error)
    open_session_response(request, response)
    return EnabledOut(enabled=True)


@router.post("/auth/disable")
def disable_auth(body: PasswordBody, request: Request, response: Response) -> EnabledOut:
    """
    Remove the app password and sign every device out

    Args:
        body (PasswordBody): current password
        request (Request): incoming request
        response (Response): outgoing response (cookie removed)
    Returns:
        EnabledOut: enabled false
    Raises:
        HTTPException: 403 wrong password, 409 auth off, 429 throttled
    """

    def run() -> None:
        """
        Disable authentication after checking the password

        Returns:
            None
        """
        with get_db() as db:
            auth.disable(db, body.password)

    run_password_action(request, run)
    clear_session_cookie(response)
    return EnabledOut(enabled=False)


@router.post("/auth/password")
def change_password(body: ChangePasswordBody, request: Request) -> SignedOutOut:
    """
    Replace the app password; other devices are signed out

    Args:
        body (ChangePasswordBody): current password and new one typed twice
        request (Request): incoming request
    Returns:
        SignedOutOut: signed_out count
    Raises:
        HTTPException: 400 rejected, 403 wrong password, 409 auth off, 429 throttled
    """
    keep_id = current_session_id(request)

    def run() -> int:
        """
        Change the password after checking the current one

        Returns:
            int: other sessions signed out
        """
        with get_db() as db:
            return auth.change_password(
                db, body.old_password, body.new_password, body.confirmation, keep_id, utc_now()
            )

    return SignedOutOut(signed_out=run_password_action(request, run))


@router.get("/auth/sessions")
def list_sessions(request: Request) -> list[SessionOut]:
    """
    List signed-in devices

    Args:
        request (Request): incoming request
    Returns:
        List[SessionOut]: sessions, most recently active first
    """
    current_id = current_session_id(request)
    with get_db() as db:
        return [session_out(session, current_id) for session in auth.list_sessions(db, utc_now())]


@router.delete("/auth/sessions/{session_id}")
def revoke_session(session_id: str, request: Request, response: Response) -> RevokedOut:
    """
    Sign one device out (the caller's own clears its cookie)

    Args:
        session_id (str): public session id
        request (Request): incoming request
        response (Response): outgoing response
    Returns:
        RevokedOut: current true when the caller signed itself out
    Raises:
        HTTPException: 404 unknown session
    """
    is_current = session_id == current_session_id(request)
    with get_db() as db:
        if not auth.revoke_session(db, session_id):
            raise HTTPException(status_code=404, detail="Session not found.")
    if is_current:
        clear_session_cookie(response)
    return RevokedOut(current=is_current)


@router.delete("/auth/sessions")
def revoke_other_sessions(request: Request) -> SignedOutOut:
    """
    Sign every other device out

    Args:
        request (Request): incoming request
    Returns:
        SignedOutOut: signed_out count
    """
    keep_id = current_session_id(request)
    with get_db() as db:
        return SignedOutOut(signed_out=auth.revoke_other_sessions(db, keep_id))


def authorize_request(token: str | None, ip_address: str) -> auth.AuthVerdict:
    """
    Check a request's cookie (blocking: run in a worker thread)

    Args:
        token (str | None): cookie value
        ip_address (str): client address
    Returns:
        auth.AuthVerdict: allowed or not, with a renewed expiry
    """
    with get_db() as db:
        return auth.authorize(db, token, session_policy(), ip_address, utc_now())


class AuthMiddleware(BaseHTTPMiddleware):
    """Answer 401 to every API call without a valid session while a password is set."""

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        """
        Let public paths and signed-in requests through, refresh sliding cookies

        Args:
            request (Request): incoming request
            call_next (Callable[[Request], Awaitable[Response]]): next handler
        Returns:
            Response: API response or 401
        """
        if request.url.path in PUBLIC_PATHS:
            return await call_next(request)
        token = request.cookies.get(COOKIE_NAME)
        verdict = await run_in_threadpool(authorize_request, token, client_address(request))
        if not verdict.allowed:
            return JSONResponse({"detail": AUTH_REQUIRED}, status_code=401)
        response = await call_next(request)
        if token is not None and verdict.renewed_until is not None:
            await run_in_threadpool(
                set_session_cookie, response, token, verdict.renewed_until, utc_now()
            )
        return response
