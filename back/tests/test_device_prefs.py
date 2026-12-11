from collections.abc import Callable, Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import views.devices
from db.models import Base

SessionFactory = Callable[[], Session]
THEME_KEY = "athena.theme"
HISTORY_KEY = "ac.search-history.mail"


@pytest.fixture
def factory(monkeypatch: pytest.MonkeyPatch) -> Iterator[SessionFactory]:
    """
    Point the device views and settings to an in-memory SQLite database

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
    monkeypatch.setattr("views.devices.get_db", session_factory)
    monkeypatch.setattr("views.settings.get_db", session_factory)
    yield session_factory
    engine.dispose()


def new_client() -> TestClient:
    """
    Client of the device router, with its own cookie jar (one browser)

    Returns:
        TestClient: client
    """
    app = FastAPI()
    app.include_router(views.devices.router)
    return TestClient(app)


def set_pref(client: TestClient, key: str, value: str | None) -> dict[str, object]:
    """
    Change one preference of the client's device

    Args:
        client (TestClient): client
        key (str): storage key
        value (str | None): new value, None removes
    Returns:
        dict[str, object]: answer
    """
    response = client.patch("/device/prefs", json={"changes": {key: value}})
    assert response.status_code == 200
    return response.json()


def test_theme_survives_a_lost_browser_storage(factory: SessionFactory) -> None:
    """
    Keep the theme server side: a browser that lost its storage gets it back by cookie

    Args:
        factory (SessionFactory): database fixture
    Returns:
        None
    """
    browser = new_client()
    device_id = browser.get("/device/prefs").json()["device_id"]
    set_pref(browser, THEME_KEY, "light")
    again = browser.get("/device/prefs").json()
    assert (again["device_id"], again["prefs"]) == (device_id, {THEME_KEY: "light"})


def test_header_copy_restores_a_lost_cookie(factory: SessionFactory) -> None:
    """
    Find the device by its X-Device-Id copy when the cookie is gone

    Args:
        factory (SessionFactory): database fixture
    Returns:
        None
    """
    browser = new_client()
    device_id = browser.get("/device/prefs").json()["device_id"]
    set_pref(browser, THEME_KEY, "dark")
    browser.cookies.clear()
    answer = browser.get("/device/prefs", headers={"x-device-id": device_id}).json()
    assert (answer["device_id"], answer["prefs"]) == (device_id, {THEME_KEY: "dark"})
    assert browser.cookies.get("ac_device") == device_id


def test_devices_keep_their_own_look_but_share_search_history(
    factory: SessionFactory,
) -> None:
    """
    Theme per device; search history shared by every device

    Args:
        factory (SessionFactory): database fixture
    Returns:
        None
    """
    laptop, phone = new_client(), new_client()
    set_pref(laptop, THEME_KEY, "dark")
    set_pref(laptop, HISTORY_KEY, '["invoice"]')
    prefs = phone.get("/device/prefs").json()["prefs"]
    assert prefs == {HISTORY_KEY: '["invoice"]'}


def test_new_devices_start_from_the_saved_default(factory: SessionFactory) -> None:
    """
    Copy a device's look into the defaults; new devices start from it until cleared

    Args:
        factory (SessionFactory): database fixture
    Returns:
        None
    """
    laptop = new_client()
    laptop_id = set_pref(laptop, THEME_KEY, "light")["device_id"]
    assert laptop.put("/devices/default", json={"device_id": laptop_id}).status_code == 200
    assert laptop.get("/devices").json()["has_default"] is True
    assert new_client().get("/device/prefs").json()["prefs"] == {THEME_KEY: "light"}
    laptop.delete("/devices/default")
    assert new_client().get("/device/prefs").json()["prefs"] == {}


def test_refuses_unknown_keys_and_huge_values(factory: SessionFactory) -> None:
    """
    Store only front storage keys, of bounded size

    Args:
        factory (SessionFactory): database fixture
    Returns:
        None
    """
    browser = new_client()
    bad_key = browser.patch("/device/prefs", json={"changes": {"evil": "x"}})
    huge = browser.patch("/device/prefs", json={"changes": {THEME_KEY: "x" * 9000}})
    assert (bad_key.status_code, huge.status_code) == (422, 422)


def test_list_rename_and_forget_devices(factory: SessionFactory) -> None:
    """
    List devices with the caller marked, rename and delete one

    Args:
        factory (SessionFactory): database fixture
    Returns:
        None
    """
    laptop, phone = new_client(), new_client()
    laptop_id = laptop.get("/device/prefs").json()["device_id"]
    phone_id = phone.get("/device/prefs").json()["device_id"]
    assert laptop.patch(f"/devices/{phone_id}", json={"label": " Phone "}).status_code == 204
    devices = {item["id"]: item for item in laptop.get("/devices").json()["devices"]}
    assert devices[laptop_id]["current"] and not devices[phone_id]["current"]
    assert devices[phone_id]["label"] == "Phone"
    assert laptop.delete(f"/devices/{phone_id}").status_code == 204
    assert laptop.delete(f"/devices/{phone_id}").status_code == 404
