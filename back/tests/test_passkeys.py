import hashlib
import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

import cbor2
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from webauthn.helpers import bytes_to_base64url

import views.auth
import views.passkeys
from controllers import auth, passkeys
from db.models import Base

SessionFactory = Callable[[], Session]

ORIGIN = "https://athena.example:8401"
RP_ID = "athena.example"
PASSWORD = "correct horse battery"
NOW = datetime(2026, 12, 5, 10, 0)
FLAG_USER_PRESENT = 0x01
FLAG_USER_VERIFIED = 0x04
FLAG_ATTESTED = 0x40
COORDINATE_BYTES = 32
AAGUID = bytes(16)
CREDENTIAL_ID_BYTES = 16


@dataclass
class SoftAuthenticator:
    """Minimal WebAuthn authenticator: one P-256 key, "none" attestation."""

    origin: str = ORIGIN
    rp_id: str = RP_ID
    credential_id: bytes = field(default_factory=lambda: bytes(range(CREDENTIAL_ID_BYTES)))
    key: ec.EllipticCurvePrivateKey = field(
        default_factory=lambda: ec.generate_private_key(ec.SECP256R1())
    )
    sign_count: int = 0

    def client_data(self, kind: str, options: dict[str, Any]) -> bytes:
        """
        Build clientDataJSON for a ceremony

        Args:
            kind (str): webauthn.create or webauthn.get
            options (dict[str, Any]): options sent by the server
        Returns:
            bytes: clientDataJSON
        """
        payload = {"type": kind, "challenge": options["challenge"], "origin": self.origin}
        return json.dumps(payload).encode()

    def cose_key(self) -> bytes:
        """
        Encode the public key as COSE (EC2, ES256)

        Returns:
            bytes: CBOR map
        """
        numbers = self.key.public_key().public_numbers()
        return cbor2.dumps(
            {
                1: 2,
                3: -7,
                -1: 1,
                -2: numbers.x.to_bytes(COORDINATE_BYTES, "big"),
                -3: numbers.y.to_bytes(COORDINATE_BYTES, "big"),
            }
        )

    def auth_data(self, flags: int, attested: bytes = b"") -> bytes:
        """
        Build authenticator data

        Args:
            flags (int): flag byte
            attested (bytes): attested credential data (registration only)
        Returns:
            bytes: authenticator data
        """
        rp_hash = hashlib.sha256(self.rp_id.encode()).digest()
        return rp_hash + bytes([flags]) + self.sign_count.to_bytes(4, "big") + attested

    def create(self, options: dict[str, Any]) -> dict[str, Any]:
        """
        Answer navigator.credentials.create

        Args:
            options (dict[str, Any]): creation options
        Returns:
            dict[str, Any]: credential JSON
        """
        attested = (
            AAGUID + len(self.credential_id).to_bytes(2, "big") + self.credential_id + self.cose_key()
        )
        flags = FLAG_USER_PRESENT | FLAG_USER_VERIFIED | FLAG_ATTESTED
        attestation = cbor2.dumps(
            {"fmt": "none", "attStmt": {}, "authData": self.auth_data(flags, attested)}
        )
        encoded_id = bytes_to_base64url(self.credential_id)
        return {
            "id": encoded_id,
            "rawId": encoded_id,
            "type": "public-key",
            "response": {
                "clientDataJSON": bytes_to_base64url(self.client_data("webauthn.create", options)),
                "attestationObject": bytes_to_base64url(attestation),
            },
        }

    def get(self, options: dict[str, Any]) -> dict[str, Any]:
        """
        Answer navigator.credentials.get

        Args:
            options (dict[str, Any]): request options
        Returns:
            dict[str, Any]: credential JSON
        """
        self.sign_count += 1
        data = self.auth_data(FLAG_USER_PRESENT | FLAG_USER_VERIFIED)
        client_data = self.client_data("webauthn.get", options)
        signed = data + hashlib.sha256(client_data).digest()
        signature = self.key.sign(signed, ec.ECDSA(hashes.SHA256()))
        encoded_id = bytes_to_base64url(self.credential_id)
        return {
            "id": encoded_id,
            "rawId": encoded_id,
            "type": "public-key",
            "response": {
                "clientDataJSON": bytes_to_base64url(client_data),
                "authenticatorData": bytes_to_base64url(data),
                "signature": bytes_to_base64url(signature),
            },
        }


@pytest.fixture
def factory(monkeypatch: pytest.MonkeyPatch) -> Iterator[SessionFactory]:
    """
    Point auth and passkey views to an in-memory SQLite database

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        Iterator[SessionFactory]: session factory
    """
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    session_factory: SessionFactory = sessionmaker(bind=engine)
    for module in ("views.auth", "views.passkeys", "views.settings"):
        monkeypatch.setattr(f"{module}.get_db", session_factory)
    monkeypatch.setattr(views.auth, "throttle", auth.LoginThrottle())
    monkeypatch.setattr(views.passkeys, "challenges", passkeys.ChallengeStore())
    yield session_factory
    engine.dispose()


def make_client(origin: str = ORIGIN) -> TestClient:
    """
    Client of an app with the auth guard, auth and passkey routes

    Args:
        origin (str): Origin header sent on every request
    Returns:
        TestClient: client (keeps cookies)
    """
    app = FastAPI()
    app.add_middleware(views.auth.AuthMiddleware)
    app.include_router(views.auth.router)
    app.include_router(views.passkeys.router)
    return TestClient(app, headers={"origin": origin})


def register(client: TestClient, device: SoftAuthenticator, name: str = "Laptop") -> Any:
    """
    Run the registration ceremony through the API

    Args:
        client (TestClient): signed-in client
        device (SoftAuthenticator): authenticator
        name (str): passkey name
    Returns:
        Any: verify response
    """
    started = client.post("/auth/passkeys/register/options").json()
    credential = device.create(started["options"])
    return client.post(
        "/auth/passkeys/register/verify",
        json={"challenge_id": started["challenge_id"], "name": name, "credential": credential},
    )


def login(client: TestClient, device: SoftAuthenticator) -> Any:
    """
    Run the sign-in ceremony through the API

    Args:
        client (TestClient): client
        device (SoftAuthenticator): authenticator
    Returns:
        Any: verify response
    """
    started = client.post("/auth/passkeys/login/options").json()
    credential = device.get(started["options"])
    return client.post(
        "/auth/passkeys/login/verify",
        json={"challenge_id": started["challenge_id"], "credential": credential},
    )


@pytest.fixture
def owner(factory: SessionFactory) -> TestClient:
    """
    Signed-in client with authentication enabled

    Args:
        factory (SessionFactory): database fixture
    Returns:
        TestClient: client
    """
    client = make_client()
    response = client.post(
        "/auth/enable", json={"password": PASSWORD, "confirmation": PASSWORD}
    )
    assert response.status_code == 200
    return client


def test_relying_party_from_origin() -> None:
    party = passkeys.relying_party("https://athena.example:8401")
    assert party == passkeys.RelyingParty(rp_id=RP_ID, origin=ORIGIN)
    with pytest.raises(passkeys.PasskeyError):
        passkeys.relying_party(None)
    with pytest.raises(passkeys.PasskeyError):
        passkeys.relying_party("file:///etc")


def test_challenge_is_single_use_and_expires() -> None:
    store = passkeys.ChallengeStore(ttl=timedelta(minutes=5))
    first = store.issue(b"abc", passkeys.PURPOSE_LOGIN, NOW)
    assert store.take(first, passkeys.PURPOSE_LOGIN, NOW) == b"abc"
    with pytest.raises(passkeys.PasskeyError):
        store.take(first, passkeys.PURPOSE_LOGIN, NOW)
    late = store.issue(b"abc", passkeys.PURPOSE_LOGIN, NOW)
    with pytest.raises(passkeys.PasskeyError):
        store.take(late, passkeys.PURPOSE_LOGIN, NOW + timedelta(minutes=6))
    wrong = store.issue(b"abc", passkeys.PURPOSE_REGISTER, NOW)
    with pytest.raises(passkeys.PasskeyError):
        store.take(wrong, passkeys.PURPOSE_LOGIN, NOW)


def test_register_then_sign_in_with_passkey(owner: TestClient) -> None:
    device = SoftAuthenticator()
    registered = register(owner, device)
    assert registered.status_code == 200
    assert registered.json()["name"] == "Laptop"
    assert owner.get("/auth/status").json()["passkeys"] == 1

    other = make_client()
    assert other.get("/auth/sessions").status_code == 401
    assert login(other, device).status_code == 200
    assert other.get("/auth/sessions").status_code == 200
    listed = owner.get("/auth/passkeys").json()
    assert listed[0]["last_used"] is not None


def test_registration_needs_session_and_auth(factory: SessionFactory) -> None:
    client = make_client()
    assert client.post("/auth/passkeys/register/options").status_code == 409
    client.post("/auth/enable", json={"password": PASSWORD, "confirmation": PASSWORD})
    stranger = make_client()
    assert stranger.post("/auth/passkeys/register/options").status_code == 401


def test_wrong_origin_is_refused(owner: TestClient) -> None:
    device = SoftAuthenticator(origin="https://evil.example")
    response = register(owner, device)
    assert response.status_code == 400
    assert owner.get("/auth/status").json()["passkeys"] == 0


def test_foreign_key_cannot_sign_in(owner: TestClient) -> None:
    device = SoftAuthenticator()
    register(owner, device)
    impostor = SoftAuthenticator(credential_id=device.credential_id)
    response = login(make_client(), impostor)
    assert response.status_code == 403


def test_replayed_challenge_is_refused(owner: TestClient) -> None:
    device = SoftAuthenticator()
    register(owner, device)
    other = make_client()
    started = other.post("/auth/passkeys/login/options").json()
    body = {"challenge_id": started["challenge_id"], "credential": device.get(started["options"])}
    assert other.post("/auth/passkeys/login/verify", json=body).status_code == 200
    assert make_client().post("/auth/passkeys/login/verify", json=body).status_code == 403


def test_login_options_need_a_passkey(owner: TestClient) -> None:
    assert make_client().post("/auth/passkeys/login/options").status_code == 400


def test_delete_passkey_and_disable_forgets_them(owner: TestClient) -> None:
    first = SoftAuthenticator()
    second = SoftAuthenticator(credential_id=b"second-credential")
    register(owner, first)
    register(owner, second, "Phone")
    first_id = bytes_to_base64url(first.credential_id)
    assert owner.delete(f"/auth/passkeys/{first_id}").status_code == 204
    assert owner.delete(f"/auth/passkeys/{first_id}").status_code == 404
    assert [item["name"] for item in owner.get("/auth/passkeys").json()] == ["Phone"]
    owner.post("/auth/disable", json={"password": PASSWORD})
    owner.post("/auth/enable", json={"password": PASSWORD, "confirmation": PASSWORD})
    assert owner.get("/auth/passkeys").json() == []


def test_registration_rejects_blank_name(owner: TestClient) -> None:
    response = register(owner, SoftAuthenticator(), "   ")
    assert response.status_code == 400
