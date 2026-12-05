"""Passkey routes: register, list and remove passkeys, sign in with one."""

from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel

from controllers import auth, passkeys
from db import get_db
from db.models import AuthPasskey, utc_now
from views import auth as auth_views
from views.auth import AuthenticatedOut, guard_attempt, iso_utc, replace_session

router = APIRouter(tags=["Auth"])

challenges = passkeys.ChallengeStore()
ORIGIN_HEADER = "origin"


class OptionsOut(BaseModel):
    challenge_id: str
    # PublicKeyCredentialCreationOptionsJSON / RequestOptionsJSON for the browser.
    options: dict[str, Any]


class RegisterBody(BaseModel):
    challenge_id: str
    name: str
    # PublicKeyCredential.toJSON() of the browser, checked by webauthn.
    credential: dict[str, Any]


class LoginBody(BaseModel):
    challenge_id: str
    credential: dict[str, Any]


class PasskeyOut(BaseModel):
    id: str
    name: str
    created: str
    last_used: str | None


def party_of(request: Request) -> passkeys.RelyingParty:
    """
    Read the relying party from the browser origin

    Args:
        request (Request): incoming request
    Returns:
        passkeys.RelyingParty: site
    Raises:
        HTTPException: 400 when the origin is missing
    """
    try:
        return passkeys.relying_party(request.headers.get(ORIGIN_HEADER))
    except passkeys.PasskeyError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


def require_enabled() -> None:
    """
    Refuse passkey actions while no password is set

    Returns:
        None
    Raises:
        HTTPException: 409 when authentication is off
    """
    with get_db() as db:
        if not auth.is_enabled(db):
            raise HTTPException(status_code=409, detail="Authentication is not enabled.")


def passkey_out(passkey: AuthPasskey) -> PasskeyOut:
    """
    Describe a passkey for the settings list

    Args:
        passkey (AuthPasskey): stored passkey
    Returns:
        PasskeyOut: public fields, never the key
    """
    return PasskeyOut(
        id=passkey.id,
        name=passkey.name,
        created=iso_utc(passkey.created),
        last_used=iso_utc(passkey.last_used) if passkey.last_used else None,
    )


@router.post("/auth/passkeys/register/options")
def register_options(request: Request) -> OptionsOut:
    """
    Start registering a passkey on this device

    Args:
        request (Request): incoming request
    Returns:
        OptionsOut: challenge id and creation options
    Raises:
        HTTPException: 400 missing origin, 409 auth off
    """
    require_enabled()
    party = party_of(request)
    with get_db() as db:
        challenge, options = passkeys.registration_options(db, party)
    challenge_id = challenges.issue(challenge, passkeys.PURPOSE_REGISTER, utc_now())
    return OptionsOut(challenge_id=challenge_id, options=options)


@router.post("/auth/passkeys/register/verify")
def register_verify(body: RegisterBody, request: Request) -> PasskeyOut:
    """
    Store the passkey the browser created

    Args:
        body (RegisterBody): challenge id, name and browser answer
        request (Request): incoming request
    Returns:
        PasskeyOut: stored passkey
    Raises:
        HTTPException: 400 refused passkey or expired request, 409 auth off
    """
    require_enabled()
    party = party_of(request)
    now = utc_now()
    try:
        challenge = challenges.take(body.challenge_id, passkeys.PURPOSE_REGISTER, now)
        with get_db() as db:
            passkey = passkeys.register(db, party, challenge, body.credential, body.name, now)
            return passkey_out(passkey)
    except passkeys.PasskeyError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.get("/auth/passkeys")
def list_passkeys() -> list[PasskeyOut]:
    """
    List registered passkeys

    Returns:
        list[PasskeyOut]: passkeys, newest first
    """
    with get_db() as db:
        return [passkey_out(passkey) for passkey in passkeys.list_passkeys(db)]


@router.delete("/auth/passkeys/{passkey_id}", status_code=204)
def delete_passkey(passkey_id: str) -> Response:
    """
    Forget one passkey

    Args:
        passkey_id (str): credential id
    Returns:
        Response: empty 204
    Raises:
        HTTPException: 404 unknown passkey
    """
    with get_db() as db:
        if not passkeys.delete_passkey(db, passkey_id):
            raise HTTPException(status_code=404, detail="Passkey not found.")
    return Response(status_code=204)


@router.post("/auth/passkeys/login/options")
def login_options(request: Request) -> OptionsOut:
    """
    Start signing in with a passkey

    Args:
        request (Request): incoming request
    Returns:
        OptionsOut: challenge id and request options
    Raises:
        HTTPException: 400 missing origin or no passkey, 409 auth off
    """
    require_enabled()
    party = party_of(request)
    try:
        with get_db() as db:
            challenge, options = passkeys.authentication_options(db, party)
    except passkeys.PasskeyError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    challenge_id = challenges.issue(challenge, passkeys.PURPOSE_LOGIN, utc_now())
    return OptionsOut(challenge_id=challenge_id, options=options)


@router.post("/auth/passkeys/login/verify")
def login_verify(body: LoginBody, request: Request, response: Response) -> AuthenticatedOut:
    """
    Sign in with the browser's passkey answer

    Args:
        body (LoginBody): challenge id and browser answer
        request (Request): incoming request
        response (Response): outgoing response (cookie)
    Returns:
        AuthenticatedOut: authenticated
    Raises:
        HTTPException: 403 refused passkey, 409 auth off, 429 throttled
    """
    require_enabled()
    party = party_of(request)
    client = guard_attempt(request)
    now = utc_now()
    try:
        challenge = challenges.take(body.challenge_id, passkeys.PURPOSE_LOGIN, now)
        with get_db() as db:
            passkeys.authenticate(db, party, challenge, body.credential, now)
    except passkeys.PasskeyError as error:
        auth_views.throttle.record_failure(client, now)
        raise HTTPException(status_code=403, detail=str(error)) from error
    auth_views.throttle.reset(client)
    replace_session(request, response)
    return AuthenticatedOut(authenticated=True)
