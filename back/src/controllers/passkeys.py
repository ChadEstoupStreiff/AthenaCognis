"""Passkeys (WebAuthn): register a device credential, sign in with it instead of the password."""

import json
import secrets
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session
from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url
from webauthn.helpers.exceptions import WebAuthnException
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from db.models import AuthPasskey

RP_NAME = "AthenaCognis"
# Single-user app: every passkey belongs to the same account.
USER_ID = b"athenacognis-owner"
USER_NAME = "AthenaCognis"
CHALLENGE_TTL = timedelta(minutes=5)
CHALLENGE_ID_BYTES = 16
NAME_MAX_LENGTH = 128
ALLOWED_SCHEMES = ("http", "https")
PURPOSE_REGISTER = "register"
PURPOSE_LOGIN = "login"

# Browser credential JSON (`PublicKeyCredential.toJSON()`): free-form, validated by webauthn.
CredentialJson = dict[str, Any]


class PasskeyError(Exception):
    """Passkey request refused (message is safe to show)."""


@dataclass(frozen=True)
class RelyingParty:
    """Site the passkey is bound to: the browser origin and its host name."""

    rp_id: str
    origin: str


@dataclass(frozen=True)
class PendingChallenge:
    """Challenge waiting for the browser's answer."""

    challenge: bytes
    purpose: str
    expires: datetime


def relying_party(origin: str | None) -> RelyingParty:
    """
    Derive the relying party from the browser Origin header

    Args:
        origin (str | None): Origin header, e.g. https://athena.example:8401
    Returns:
        RelyingParty: rp_id (host name) and origin
    Raises:
        PasskeyError: when the origin is missing or not http(s)
    """
    parts = urlsplit(origin or "")
    if parts.scheme not in ALLOWED_SCHEMES or not parts.hostname:
        raise PasskeyError("Missing browser origin.")
    return RelyingParty(rp_id=parts.hostname, origin=f"{parts.scheme}://{parts.netloc}")


class ChallengeStore:
    """One-time challenges in memory, each usable once before it expires."""

    def __init__(self, ttl: timedelta = CHALLENGE_TTL) -> None:
        """
        Set the lifetime of challenges

        Args:
            ttl (timedelta): time the browser has to answer
        Returns:
            None
        """
        self.ttl = ttl
        self._pending: dict[str, PendingChallenge] = {}
        self._lock = threading.Lock()

    def issue(self, challenge: bytes, purpose: str, now: datetime) -> str:
        """
        Remember a challenge and give its id

        Args:
            challenge (bytes): challenge sent to the browser
            purpose (str): register or login
            now (datetime): naive UTC now
        Returns:
            str: challenge id the browser sends back
        """
        challenge_id = secrets.token_urlsafe(CHALLENGE_ID_BYTES)
        with self._lock:
            self._pending = {
                key: pending for key, pending in self._pending.items() if pending.expires > now
            }
            self._pending[challenge_id] = PendingChallenge(challenge, purpose, now + self.ttl)
        return challenge_id

    def take(self, challenge_id: str, purpose: str, now: datetime) -> bytes:
        """
        Consume a challenge

        Args:
            challenge_id (str): id from issue
            purpose (str): expected purpose
            now (datetime): naive UTC now
        Returns:
            bytes: challenge
        Raises:
            PasskeyError: when unknown, expired or issued for another purpose
        """
        with self._lock:
            pending = self._pending.pop(challenge_id, None)
        if pending is None or pending.purpose != purpose or pending.expires <= now:
            raise PasskeyError("The passkey request expired. Try again.")
        return pending.challenge


def _descriptors(db: Session) -> list[PublicKeyCredentialDescriptor]:
    """
    Describe every registered passkey for the browser

    Args:
        db (Session): database session
    Returns:
        list[PublicKeyCredentialDescriptor]: credential ids
    """
    ids = db.scalars(select(AuthPasskey.id)).all()
    return [PublicKeyCredentialDescriptor(id=base64url_to_bytes(key)) for key in ids]


def registration_options(db: Session, party: RelyingParty) -> tuple[bytes, dict[str, Any]]:
    """
    Build the options of navigator.credentials.create

    Args:
        db (Session): database session
        party (RelyingParty): site
    Returns:
        tuple[bytes, dict[str, Any]]: challenge and JSON options
    """
    options = generate_registration_options(
        rp_id=party.rp_id,
        rp_name=RP_NAME,
        user_id=USER_ID,
        user_name=USER_NAME,
        exclude_credentials=_descriptors(db),
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.PREFERRED,
            user_verification=UserVerificationRequirement.PREFERRED,
        ),
    )
    return options.challenge, json.loads(options_to_json(options))


def clean_name(name: str) -> str:
    """
    Trim a passkey name and check it is usable

    Args:
        name (str): typed name
    Returns:
        str: trimmed name
    Raises:
        PasskeyError: when empty or too long
    """
    trimmed = name.strip()
    if not trimmed:
        raise PasskeyError("Name the passkey.")
    if len(trimmed) > NAME_MAX_LENGTH:
        raise PasskeyError(f"Use at most {NAME_MAX_LENGTH} characters.")
    return trimmed


def register(
    db: Session,
    party: RelyingParty,
    challenge: bytes,
    credential: CredentialJson,
    name: str,
    now: datetime,
) -> AuthPasskey:
    """
    Verify a new credential and store it

    Args:
        db (Session): database session
        party (RelyingParty): site
        challenge (bytes): challenge sent with the options
        credential (CredentialJson): browser answer
        name (str): label shown in settings
        now (datetime): naive UTC now
    Returns:
        AuthPasskey: stored passkey
    Raises:
        PasskeyError: when the name or the credential is refused
    """
    label = clean_name(name)
    try:
        verified = verify_registration_response(
            credential=credential,
            expected_challenge=challenge,
            expected_rp_id=party.rp_id,
            expected_origin=party.origin,
        )
    except WebAuthnException as error:
        raise PasskeyError(f"Passkey refused: {error}") from error
    passkey = AuthPasskey(
        id=bytes_to_base64url(verified.credential_id),
        public_key=bytes_to_base64url(verified.credential_public_key),
        sign_count=verified.sign_count,
        name=label,
        created=now,
    )
    db.add(passkey)
    db.commit()
    return passkey


def authentication_options(db: Session, party: RelyingParty) -> tuple[bytes, dict[str, Any]]:
    """
    Build the options of navigator.credentials.get

    Args:
        db (Session): database session
        party (RelyingParty): site
    Returns:
        tuple[bytes, dict[str, Any]]: challenge and JSON options
    Raises:
        PasskeyError: when no passkey is registered
    """
    descriptors = _descriptors(db)
    if not descriptors:
        raise PasskeyError("No passkey is registered.")
    options = generate_authentication_options(
        rp_id=party.rp_id,
        allow_credentials=descriptors,
        user_verification=UserVerificationRequirement.PREFERRED,
    )
    return options.challenge, json.loads(options_to_json(options))


def authenticate(
    db: Session, party: RelyingParty, challenge: bytes, credential: CredentialJson, now: datetime
) -> AuthPasskey:
    """
    Verify a sign-in answer against its stored passkey

    Args:
        db (Session): database session
        party (RelyingParty): site
        challenge (bytes): challenge sent with the options
        credential (CredentialJson): browser answer
        now (datetime): naive UTC now
    Returns:
        AuthPasskey: passkey used (sign count and last use updated)
    Raises:
        PasskeyError: when the passkey is unknown or the answer is refused
    """
    passkey = db.get(AuthPasskey, str(credential.get("id", "")))
    if passkey is None:
        raise PasskeyError("Unknown passkey.")
    try:
        verified = verify_authentication_response(
            credential=credential,
            expected_challenge=challenge,
            expected_rp_id=party.rp_id,
            expected_origin=party.origin,
            credential_public_key=base64url_to_bytes(passkey.public_key),
            credential_current_sign_count=passkey.sign_count,
        )
    except WebAuthnException as error:
        raise PasskeyError(f"Passkey refused: {error}") from error
    passkey.sign_count = verified.new_sign_count
    passkey.last_used = now
    db.commit()
    return passkey


def list_passkeys(db: Session) -> list[AuthPasskey]:
    """
    List registered passkeys, newest first

    Args:
        db (Session): database session
    Returns:
        list[AuthPasskey]: passkeys
    """
    return list(db.scalars(select(AuthPasskey).order_by(AuthPasskey.created.desc())))


def count_passkeys(db: Session) -> int:
    """
    Count registered passkeys

    Args:
        db (Session): database session
    Returns:
        int: passkeys
    """
    return int(db.scalar(select(func.count()).select_from(AuthPasskey)) or 0)


def delete_passkey(db: Session, passkey_id: str) -> bool:
    """
    Forget one passkey

    Args:
        db (Session): database session
        passkey_id (str): credential id
    Returns:
        bool: True when a passkey was removed
    """
    passkey = db.get(AuthPasskey, passkey_id)
    if passkey is None:
        return False
    db.delete(passkey)
    db.commit()
    return True


def delete_all(db: Session) -> None:
    """
    Forget every passkey (caller commits)

    Args:
        db (Session): database session
    Returns:
        None
    """
    db.execute(delete(AuthPasskey))
