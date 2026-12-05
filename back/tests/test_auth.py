from collections.abc import Callable, Iterator
from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import views.auth
from controllers import auth
from db.models import AuthCredential, AuthSession, Base

SessionFactory = Callable[[], Session]

PASSWORD = "correct horse battery"
NEW_PASSWORD = "staple and more staple"
NOW = datetime(2026, 12, 5, 10, 0)
POLICY = auth.SessionPolicy(lifetime=timedelta(days=30), sliding=True)
FIXED_POLICY = auth.SessionPolicy(lifetime=timedelta(days=30), sliding=False)
IP = "10.0.0.2"
DEVICE_A = "Mozilla/5.0 (Macintosh) Firefox/140.0"
DEVICE_B = "Mozilla/5.0 (iPhone) Safari/18.0"


@pytest.fixture
def factory(monkeypatch: pytest.MonkeyPatch) -> Iterator[SessionFactory]:
    """
    Point the auth views and settings to an in-memory SQLite database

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
    monkeypatch.setattr("views.auth.get_db", session_factory)
    monkeypatch.setattr("views.settings.get_db", session_factory)
    monkeypatch.setattr(views.auth, "throttle", auth.LoginThrottle())
    yield session_factory
    engine.dispose()


def make_app() -> FastAPI:
    """
    Build an app with the auth guard, its routes and one protected route

    Returns:
        FastAPI: test app
    """
    app = FastAPI()
    app.add_middleware(views.auth.AuthMiddleware)
    app.include_router(views.auth.router)

    @app.get("/secret")
    def secret() -> dict[str, str]:
        """
        Stand for any protected API route

        Returns:
            dict[str, str]: payload
        """
        return {"value": "ok"}

    return app


@pytest.fixture
def client(factory: SessionFactory) -> TestClient:
    """
    Test client of the guarded app

    Args:
        factory (SessionFactory): database fixture
    Returns:
        TestClient: client (keeps cookies)
    """
    return TestClient(make_app(), headers={"user-agent": DEVICE_A})


def enable(client: TestClient) -> None:
    """
    Turn authentication on through the API

    Args:
        client (TestClient): client
    Returns:
        None
    """
    response = client.post(
        "/auth/enable", json={"password": PASSWORD, "confirmation": PASSWORD}
    )
    assert response.status_code == 200


# MARK: password hashing


def test_hash_is_salted_and_verifies() -> None:
    first = auth.hash_password(PASSWORD)
    second = auth.hash_password(PASSWORD)
    assert first != second
    assert PASSWORD not in first
    assert first.startswith("scrypt$")
    assert auth.verify_password(PASSWORD, first)
    assert not auth.verify_password("wrong", first)


@pytest.mark.parametrize("encoded", ["", "plain", "scrypt$1$2$3$!!$!!", "md5$a$b$c$d$e"])
def test_verify_rejects_malformed_hash(encoded: str) -> None:
    assert not auth.verify_password(PASSWORD, encoded)


@pytest.mark.parametrize(
    ("password", "confirmation", "message"),
    [
        ("abcdefgh", "abcdefgX", "differ"),
        ("short", "short", "at least"),
        ("x" * 2000, "x" * 2000, "at most"),
    ],
)
def test_new_password_rules(password: str, confirmation: str, message: str) -> None:
    with pytest.raises(auth.PasswordRejected, match=message):
        auth.validate_new_password(password, confirmation)


# MARK: controller


def test_enable_stores_hash_only(factory: SessionFactory) -> None:
    with factory() as db:
        auth.enable(db, PASSWORD, PASSWORD, NOW)
        stored = db.scalars(select(AuthCredential)).one()
        assert stored.password_hash != PASSWORD
        assert auth.check_password(db, PASSWORD)
        with pytest.raises(auth.AuthStateError):
            auth.enable(db, PASSWORD, PASSWORD, NOW)


def test_sliding_session_is_renewed_on_activity(factory: SessionFactory) -> None:
    with factory() as db:
        auth.enable(db, PASSWORD, PASSWORD, NOW)
        token, session = auth.open_session(db, POLICY, DEVICE_A, IP, NOW)
        soon = auth.authorize(db, token, POLICY, IP, NOW + timedelta(seconds=10))
        assert soon.allowed and soon.renewed_until is None
        later = NOW + timedelta(days=10)
        verdict = auth.authorize(db, token, POLICY, "10.0.0.9", later)
        assert verdict.allowed
        assert verdict.renewed_until == later + POLICY.lifetime
        db.refresh(session)
        assert session.ip_address == "10.0.0.9"
        assert session.token_hash == auth.hash_token(token)


def test_fixed_session_expires(factory: SessionFactory) -> None:
    with factory() as db:
        auth.enable(db, PASSWORD, PASSWORD, NOW)
        token, _ = auth.open_session(db, FIXED_POLICY, DEVICE_A, IP, NOW)
        middle = auth.authorize(db, token, FIXED_POLICY, IP, NOW + timedelta(days=20))
        assert middle.allowed and middle.renewed_until is None
        expired = auth.authorize(db, token, FIXED_POLICY, IP, NOW + timedelta(days=31))
        assert not expired.allowed


def test_authorize_allows_everything_when_disabled(factory: SessionFactory) -> None:
    with factory() as db:
        assert auth.authorize(db, None, POLICY, IP, NOW).allowed


def test_change_password_signs_other_devices_out(factory: SessionFactory) -> None:
    with factory() as db:
        auth.enable(db, PASSWORD, PASSWORD, NOW)
        _, mine = auth.open_session(db, POLICY, DEVICE_A, IP, NOW)
        auth.open_session(db, POLICY, DEVICE_B, IP, NOW)
        with pytest.raises(auth.WrongPassword):
            auth.change_password(db, "nope", NEW_PASSWORD, NEW_PASSWORD, mine.id, NOW)
        signed_out = auth.change_password(db, PASSWORD, NEW_PASSWORD, NEW_PASSWORD, mine.id, NOW)
        assert signed_out == 1
        assert [session.id for session in auth.list_sessions(db, NOW)] == [mine.id]
        assert auth.check_password(db, NEW_PASSWORD)
        assert not auth.check_password(db, PASSWORD)


def test_throttle_blocks_then_forgets() -> None:
    throttle = auth.LoginThrottle(window=timedelta(minutes=15), max_per_client=2, max_global=3)
    throttle.record_failure("a", NOW)
    assert not throttle.is_blocked("a", NOW)
    throttle.record_failure("a", NOW)
    assert throttle.is_blocked("a", NOW)
    assert not throttle.is_blocked("b", NOW)
    throttle.record_failure("b", NOW)
    assert throttle.is_blocked("b", NOW)
    assert not throttle.is_blocked("a", NOW + timedelta(minutes=16))


# MARK: API


def test_api_is_open_while_disabled(client: TestClient) -> None:
    assert client.get("/secret").status_code == 200
    status = client.get("/auth/status").json()
    assert status["enabled"] is False
    assert status["authenticated"] is True


def test_enable_signs_caller_in_and_locks_others(client: TestClient, factory: SessionFactory) -> None:
    enable(client)
    cookie = client.cookies.get(views.auth.COOKIE_NAME)
    assert cookie
    assert client.get("/secret").status_code == 200
    stranger = TestClient(make_app())
    refused = stranger.get("/secret")
    assert refused.status_code == 401
    assert refused.json() == {"detail": views.auth.AUTH_REQUIRED}
    assert stranger.get("/auth/check").status_code == 401
    assert stranger.get("/auth/status").json() == {
        "enabled": True,
        "authenticated": False,
        "min_password_length": auth.MIN_PASSWORD_LENGTH,
        "passkeys": 0,
    }
    with factory() as db:
        assert db.scalars(select(AuthSession.token_hash)).one() != cookie


def test_enable_rejects_mismatch(client: TestClient) -> None:
    response = client.post(
        "/auth/enable", json={"password": PASSWORD, "confirmation": NEW_PASSWORD}
    )
    assert response.status_code == 400
    assert client.get("/auth/status").json()["enabled"] is False


def test_login_logout(client: TestClient) -> None:
    enable(client)
    other = TestClient(make_app(), headers={"user-agent": DEVICE_B})
    assert other.post("/auth/login", json={"password": "wrong"}).status_code == 403
    assert other.post("/auth/login", json={"password": PASSWORD}).status_code == 200
    assert other.get("/auth/check").status_code == 204
    assert other.post("/auth/logout").status_code == 200
    assert other.get("/secret").status_code == 401


def test_login_again_replaces_previous_session(client: TestClient) -> None:
    enable(client)
    assert client.post("/auth/login", json={"password": PASSWORD}).status_code == 200
    assert len(client.get("/auth/sessions").json()) == 1


def test_login_is_throttled(client: TestClient) -> None:
    enable(client)
    other = TestClient(make_app())
    for _ in range(auth.THROTTLE_MAX_PER_CLIENT):
        assert other.post("/auth/login", json={"password": "wrong"}).status_code == 403
    assert other.post("/auth/login", json={"password": PASSWORD}).status_code == 429


def test_sessions_list_and_revoke(client: TestClient) -> None:
    enable(client)
    other = TestClient(make_app(), headers={"user-agent": DEVICE_B})
    other.post("/auth/login", json={"password": PASSWORD})
    sessions = client.get("/auth/sessions").json()
    assert len(sessions) == 2
    assert {session["user_agent"] for session in sessions} == {DEVICE_A, DEVICE_B}
    assert "token_hash" not in sessions[0]
    other_id = next(session["id"] for session in sessions if not session["current"])
    assert client.delete(f"/auth/sessions/{other_id}").json() == {"current": False}
    assert other.get("/secret").status_code == 401
    assert client.delete(f"/auth/sessions/{other_id}").status_code == 404


def test_revoke_other_sessions_keeps_caller(client: TestClient) -> None:
    enable(client)
    other = TestClient(make_app())
    other.post("/auth/login", json={"password": PASSWORD})
    assert client.delete("/auth/sessions").json() == {"signed_out": 1}
    assert client.get("/secret").status_code == 200
    assert other.get("/secret").status_code == 401


def test_change_password_api(client: TestClient) -> None:
    enable(client)
    body = {"old_password": "wrong", "new_password": NEW_PASSWORD, "confirmation": NEW_PASSWORD}
    assert client.post("/auth/password", json=body).status_code == 403
    body["old_password"] = PASSWORD
    assert client.post("/auth/password", json=body).json() == {"signed_out": 0}
    assert client.get("/secret").status_code == 200
    other = TestClient(make_app())
    assert other.post("/auth/login", json={"password": NEW_PASSWORD}).status_code == 200


def test_disable_requires_password(client: TestClient) -> None:
    enable(client)
    assert client.post("/auth/disable", json={"password": "wrong"}).status_code == 403
    assert client.post("/auth/disable", json={"password": PASSWORD}).status_code == 200
    assert TestClient(make_app()).get("/secret").status_code == 200


def test_cookie_flags(client: TestClient, factory: SessionFactory) -> None:
    response = client.post(
        "/auth/enable", json={"password": PASSWORD, "confirmation": PASSWORD}
    )
    header = response.headers["set-cookie"].lower()
    assert "httponly" in header
    assert "samesite=strict" in header
    assert "max-age=2592000" in header
    assert "secure" not in header


def test_force_password_replaces_it_and_signs_everyone_out(factory: SessionFactory) -> None:
    with factory() as db:
        with pytest.raises(auth.AuthStateError):
            auth.force_password(db, NEW_PASSWORD, NOW)
        auth.enable(db, PASSWORD, PASSWORD, NOW)
        auth.open_session(db, POLICY, DEVICE_A, IP, NOW)
        auth.open_session(db, POLICY, DEVICE_B, IP, NOW)
        assert auth.force_password(db, NEW_PASSWORD, NOW) == 2
        assert auth.check_password(db, NEW_PASSWORD)
        assert not auth.check_password(db, PASSWORD)
        assert auth.list_sessions(db, NOW) == []


def test_reset_password_script(factory: SessionFactory, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    import reset_password

    monkeypatch.setattr(reset_password, "get_db", factory)
    assert reset_password.reset_password() == 1
    with factory() as db:
        auth.enable(db, PASSWORD, PASSWORD, NOW)
    assert reset_password.reset_password() == 0
    printed = capsys.readouterr().out
    new_password = next(
        line.split(": ", 1)[1] for line in printed.splitlines() if "New password" in line
    )
    assert len(new_password) >= auth.MIN_PASSWORD_LENGTH
    assert "change it to your own one" in printed
    with factory() as db:
        assert auth.check_password(db, new_password)
