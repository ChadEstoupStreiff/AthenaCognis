"""App password, signed-in device sessions and login throttling."""

import base64
import hashlib
import hmac
import secrets
import threading
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import Delete, delete, select
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session

from controllers import passkeys
from db.models import AuthCredential, AuthSession

MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 1024
SCRYPT_COST = 2**14
SCRYPT_BLOCK_SIZE = 8
SCRYPT_PARALLELISM = 1
SCRYPT_KEY_LENGTH = 64
# OpenSSL refuses scrypt above its default 32 MiB unless told: 128 * n * r * 2.
SCRYPT_MAX_MEMORY = 64 * 1024 * 1024
SALT_BYTES = 16
HASH_SCHEME = "scrypt"
HASH_FIELDS = 6
TOKEN_BYTES = 32
CREDENTIAL_ID = 1
# last_seen (and a sliding expiry) is written at most this often per session.
TOUCH_INTERVAL = timedelta(minutes=1)
USER_AGENT_MAX_LENGTH = 512
IP_ADDRESS_MAX_LENGTH = 64
THROTTLE_WINDOW = timedelta(minutes=15)
THROTTLE_MAX_PER_CLIENT = 5
THROTTLE_MAX_GLOBAL = 30


class AuthError(Exception):
    """Base of authentication failures (message is safe to show)."""


class PasswordRejected(AuthError):
    """New password is too short, too long or differs from its confirmation."""


class WrongPassword(AuthError):
    """Given password does not match the stored one."""


class AuthStateError(AuthError):
    """Operation does not fit the current state (enable twice, disable when off)."""


@dataclass(frozen=True)
class SessionPolicy:
    """How long a session lives and whether activity extends it."""

    lifetime: timedelta
    sliding: bool


@dataclass(frozen=True)
class AuthVerdict:
    """Outcome of checking one request."""

    allowed: bool
    session_id: str | None = None
    # Set when the session expiry moved: the cookie must be sent again.
    renewed_until: datetime | None = None


def hash_password(password: str) -> str:
    """
    Hash a password with scrypt and a random salt

    Args:
        password (str): clear password
    Returns:
        str: encoded hash scrypt$n$r$p$salt$hash
    """
    salt = secrets.token_bytes(SALT_BYTES)
    digest = _scrypt(password, salt, SCRYPT_COST, SCRYPT_BLOCK_SIZE, SCRYPT_PARALLELISM)
    encoded_salt = base64.b64encode(salt).decode()
    encoded_digest = base64.b64encode(digest).decode()
    return (
        f"{HASH_SCHEME}${SCRYPT_COST}${SCRYPT_BLOCK_SIZE}${SCRYPT_PARALLELISM}"
        f"${encoded_salt}${encoded_digest}"
    )


def verify_password(password: str, encoded: str) -> bool:
    """
    Check a password against an encoded scrypt hash in constant time

    Args:
        password (str): clear password
        encoded (str): value produced by hash_password
    Returns:
        bool: True when the password matches
    """
    fields = encoded.split("$")
    if len(fields) != HASH_FIELDS or fields[0] != HASH_SCHEME:
        return False
    try:
        cost, block_size, parallelism = (int(field) for field in fields[1:4])
        salt = base64.b64decode(fields[4], validate=True)
        expected = base64.b64decode(fields[5], validate=True)
        digest = _scrypt(password, salt, cost, block_size, parallelism)
    except ValueError:
        # Non-numeric parameters, invalid base64 (binascii.Error) or scrypt refusing them.
        return False
    return hmac.compare_digest(digest, expected)


def _scrypt(password: str, salt: bytes, cost: int, block_size: int, parallelism: int) -> bytes:
    """
    Derive the scrypt key of a password

    Args:
        password (str): clear password
        salt (bytes): random salt
        cost (int): CPU/memory cost n
        block_size (int): block size r
        parallelism (int): parallelism p
    Returns:
        bytes: derived key
    """
    return hashlib.scrypt(
        password.encode(),
        salt=salt,
        n=cost,
        r=block_size,
        p=parallelism,
        maxmem=SCRYPT_MAX_MEMORY,
        dklen=SCRYPT_KEY_LENGTH,
    )


def validate_new_password(password: str, confirmation: str) -> None:
    """
    Reject a new password that is too short, too long or not confirmed

    Args:
        password (str): new password
        confirmation (str): same password typed again
    Returns:
        None
    Raises:
        PasswordRejected: when the password cannot be used
    """
    if password != confirmation:
        raise PasswordRejected("The two passwords differ.")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise PasswordRejected(f"Use at least {MIN_PASSWORD_LENGTH} characters.")
    if len(password) > MAX_PASSWORD_LENGTH:
        raise PasswordRejected(f"Use at most {MAX_PASSWORD_LENGTH} characters.")


def hash_token(token: str) -> str:
    """
    Hash a session token for storage and lookup

    Args:
        token (str): cookie value
    Returns:
        str: SHA-256 hex digest
    """
    return hashlib.sha256(token.encode()).hexdigest()


def _credential(db: Session) -> AuthCredential | None:
    """
    Load the stored password, if any

    Args:
        db (Session): database session
    Returns:
        AuthCredential | None: credential row or None when auth is off
    """
    return db.get(AuthCredential, CREDENTIAL_ID)


def is_enabled(db: Session) -> bool:
    """
    Tell whether a password protects the app

    Args:
        db (Session): database session
    Returns:
        bool: True when a password is set
    """
    return _credential(db) is not None


def check_password(db: Session, password: str) -> bool:
    """
    Compare a password with the stored one

    Args:
        db (Session): database session
        password (str): clear password
    Returns:
        bool: True when auth is on and the password matches
    """
    credential = _credential(db)
    return credential is not None and verify_password(password, credential.password_hash)


def _require_password(db: Session, password: str) -> AuthCredential:
    """
    Load the credential after checking the given password

    Args:
        db (Session): database session
        password (str): current password
    Returns:
        AuthCredential: stored credential
    Raises:
        AuthStateError: when auth is off
        WrongPassword: when the password does not match
    """
    credential = _credential(db)
    if credential is None:
        raise AuthStateError("Authentication is not enabled.")
    if not verify_password(password, credential.password_hash):
        raise WrongPassword("Wrong password.")
    return credential


def enable(db: Session, password: str, confirmation: str, now: datetime) -> None:
    """
    Turn authentication on with a new password

    Args:
        db (Session): database session
        password (str): new password
        confirmation (str): same password typed again
        now (datetime): naive UTC now
    Returns:
        None
    Raises:
        AuthStateError: when a password is already set
        PasswordRejected: when the password cannot be used
    """
    if is_enabled(db):
        raise AuthStateError("Authentication is already enabled.")
    validate_new_password(password, confirmation)
    db.execute(delete(AuthSession))
    passkeys.delete_all(db)
    db.add(AuthCredential(id=CREDENTIAL_ID, password_hash=hash_password(password), updated=now))
    db.commit()


def disable(db: Session, password: str) -> None:
    """
    Turn authentication off, sign every device out and forget passkeys

    Args:
        db (Session): database session
        password (str): current password
    Returns:
        None
    Raises:
        AuthStateError: when auth is off
        WrongPassword: when the password does not match
    """
    credential = _require_password(db, password)
    db.delete(credential)
    db.execute(delete(AuthSession))
    passkeys.delete_all(db)
    db.commit()


def change_password(
    db: Session,
    old_password: str,
    new_password: str,
    confirmation: str,
    keep_session_id: str | None,
    now: datetime,
) -> int:
    """
    Replace the password and sign every other device out

    Args:
        db (Session): database session
        old_password (str): current password
        new_password (str): new password
        confirmation (str): new password typed again
        keep_session_id (str | None): session of the caller, kept signed in
        now (datetime): naive UTC now
    Returns:
        int: other sessions signed out
    Raises:
        AuthStateError: when auth is off
        WrongPassword: when the current password does not match
        PasswordRejected: when the new password cannot be used
    """
    credential = _require_password(db, old_password)
    validate_new_password(new_password, confirmation)
    credential.password_hash = hash_password(new_password)
    credential.updated = now
    db.commit()
    return revoke_other_sessions(db, keep_session_id)


def force_password(db: Session, password: str, now: datetime) -> int:
    """
    Replace the password without the current one and sign every device out (recovery)

    Args:
        db (Session): database session
        password (str): new password
        now (datetime): naive UTC now
    Returns:
        int: sessions signed out
    Raises:
        AuthStateError: when auth is off
        PasswordRejected: when the password cannot be used
    """
    credential = _credential(db)
    if credential is None:
        raise AuthStateError("Authentication is not enabled: there is no password to reset.")
    validate_new_password(password, password)
    credential.password_hash = hash_password(password)
    credential.updated = now
    db.commit()
    return revoke_other_sessions(db, None)


def open_session(
    db: Session, policy: SessionPolicy, user_agent: str, ip_address: str, now: datetime
) -> tuple[str, AuthSession]:
    """
    Create a signed-in session and its secret token

    Args:
        db (Session): database session
        policy (SessionPolicy): lifetime rules
        user_agent (str): browser User-Agent
        ip_address (str): client address
        now (datetime): naive UTC now
    Returns:
        Tuple[str, AuthSession]: cookie token and stored session
    """
    purge_expired(db, now)
    token = secrets.token_urlsafe(TOKEN_BYTES)
    session = AuthSession(
        token_hash=hash_token(token),
        created=now,
        last_seen=now,
        expires=now + policy.lifetime,
        user_agent=user_agent[:USER_AGENT_MAX_LENGTH],
        ip_address=ip_address[:IP_ADDRESS_MAX_LENGTH],
    )
    db.add(session)
    db.commit()
    return token, session


def find_session(db: Session, token: str | None, now: datetime) -> AuthSession | None:
    """
    Find the live session of a cookie token

    Args:
        db (Session): database session
        token (str | None): cookie value
        now (datetime): naive UTC now
    Returns:
        AuthSession | None: session or None when missing or expired
    """
    if not token:
        return None
    session = db.scalars(
        select(AuthSession).where(AuthSession.token_hash == hash_token(token))
    ).first()
    if session is None or session.expires <= now:
        return None
    return session


def authorize(
    db: Session, token: str | None, policy: SessionPolicy, ip_address: str, now: datetime
) -> AuthVerdict:
    """
    Decide whether a request may reach the API

    Args:
        db (Session): database session
        token (str | None): cookie value
        policy (SessionPolicy): lifetime rules (sliding expiry)
        ip_address (str): client address
        now (datetime): naive UTC now
    Returns:
        AuthVerdict: allowed or not, with the session and a renewed expiry
    """
    if not is_enabled(db):
        return AuthVerdict(allowed=True)
    session = find_session(db, token, now)
    if session is None:
        return AuthVerdict(allowed=False)
    if now - session.last_seen < TOUCH_INTERVAL:
        return AuthVerdict(allowed=True, session_id=session.id)
    session.last_seen = now
    session.ip_address = ip_address[:IP_ADDRESS_MAX_LENGTH]
    renewed_until = now + policy.lifetime if policy.sliding else None
    if renewed_until is not None:
        session.expires = renewed_until
    db.commit()
    return AuthVerdict(allowed=True, session_id=session.id, renewed_until=renewed_until)


def list_sessions(db: Session, now: datetime) -> list[AuthSession]:
    """
    List live sessions, most recently active first

    Args:
        db (Session): database session
        now (datetime): naive UTC now
    Returns:
        List[AuthSession]: sessions not yet expired
    """
    statement = (
        select(AuthSession)
        .where(AuthSession.expires > now)
        .order_by(AuthSession.last_seen.desc())
    )
    return list(db.scalars(statement))


def revoke_session(db: Session, session_id: str) -> bool:
    """
    Sign one device out

    Args:
        db (Session): database session
        session_id (str): public session id
    Returns:
        bool: True when a session was removed
    """
    return _run_delete(db, delete(AuthSession).where(AuthSession.id == session_id)) > 0


def revoke_other_sessions(db: Session, keep_session_id: str | None) -> int:
    """
    Sign every device out except one

    Args:
        db (Session): database session
        keep_session_id (str | None): session kept, None signs everyone out
    Returns:
        int: sessions removed
    """
    statement = delete(AuthSession)
    if keep_session_id is not None:
        statement = statement.where(AuthSession.id != keep_session_id)
    return _run_delete(db, statement)


def purge_expired(db: Session, now: datetime) -> int:
    """
    Delete sessions past their expiry

    Args:
        db (Session): database session
        now (datetime): naive UTC now
    Returns:
        int: sessions deleted
    """
    return _run_delete(db, delete(AuthSession).where(AuthSession.expires <= now))


def _run_delete(db: Session, statement: Delete) -> int:
    """
    Execute and commit a DELETE

    Args:
        db (Session): database session
        statement (Delete): delete statement
    Returns:
        int: rows deleted
    """
    result = db.execute(statement)
    db.commit()
    return result.rowcount if isinstance(result, CursorResult) else 0


class LoginThrottle:
    """Refuse logins after too many recent failures, per client and overall."""

    def __init__(
        self,
        window: timedelta = THROTTLE_WINDOW,
        max_per_client: int = THROTTLE_MAX_PER_CLIENT,
        max_global: int = THROTTLE_MAX_GLOBAL,
    ) -> None:
        """
        Set the limits

        Args:
            window (timedelta): failures older than this are forgotten
            max_per_client (int): failures allowed per client in the window
            max_global (int): failures allowed overall in the window
        Returns:
            None
        """
        self.window = window
        self.max_per_client = max_per_client
        self.max_global = max_global
        self._failures: dict[str, deque[datetime]] = {}
        self._all_failures: deque[datetime] = deque()
        self._lock = threading.Lock()

    def is_blocked(self, client: str, now: datetime) -> bool:
        """
        Tell whether a client must wait before trying again

        Args:
            client (str): client address
            now (datetime): naive UTC now
        Returns:
            bool: True when the limit is reached
        """
        with self._lock:
            self._forget(now)
            failures = self._failures.get(client, deque())
            return (
                len(failures) >= self.max_per_client
                or len(self._all_failures) >= self.max_global
            )

    def record_failure(self, client: str, now: datetime) -> None:
        """
        Remember a failed login

        Args:
            client (str): client address
            now (datetime): naive UTC now
        Returns:
            None
        """
        with self._lock:
            self._failures.setdefault(client, deque()).append(now)
            self._all_failures.append(now)

    def reset(self, client: str) -> None:
        """
        Forget a client's failures after a successful login

        Args:
            client (str): client address
        Returns:
            None
        """
        with self._lock:
            self._failures.pop(client, None)

    def _forget(self, now: datetime) -> None:
        """
        Drop failures older than the window (caller holds the lock)

        Args:
            now (datetime): naive UTC now
        Returns:
            None
        """
        cutoff = now - self.window
        while self._all_failures and self._all_failures[0] <= cutoff:
            self._all_failures.popleft()
        for client in list(self._failures):
            failures = self._failures[client]
            while failures and failures[0] <= cutoff:
                failures.popleft()
            if not failures:
                del self._failures[client]
