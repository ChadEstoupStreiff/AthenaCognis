from collections.abc import Callable, Iterator
from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import views.manual_activity
from controllers.activity import common
from controllers.activity.base import DataSource, TimeRange
from controllers.activity.manual_entries import (
    MAX_CONTENT_CHARS,
    InvalidEntryError,
    get_entry,
    save_entry,
)
from controllers.activity.manual_source import (
    DEFAULT_TITLE,
    ManualDataSource,
    entry_title,
)
from db.models import Base

NOON = datetime(2026, 11, 18, 11)
DAY = "2026-11-18"
SessionFactory = Callable[[], Session]


@pytest.fixture(autouse=True)
def factory(monkeypatch: pytest.MonkeyPatch) -> Iterator[SessionFactory]:
    """
    Point the activity sessions to an empty in-memory SQLite database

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
    monkeypatch.setattr(common, "get_db", session_factory)
    yield session_factory
    engine.dispose()


@pytest.fixture(autouse=True)
def added(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Mark the manual source as added and enabled

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    values: dict[str, object] = {"activity_manual_added": True}
    monkeypatch.setattr(DataSource, "read_setting", staticmethod(values.get))


@pytest.fixture
def client() -> TestClient:
    """
    Test client of the manual activity router

    Returns:
        TestClient: client
    """
    app = FastAPI()
    app.include_router(views.manual_activity.router)
    return TestClient(app)


def test_save_then_update_keeps_one_entry_per_day() -> None:
    save_entry(DAY, "first", NOON)
    save_entry(DAY, "second", NOON)
    entry = get_entry(DAY)
    assert entry is not None and entry.content == "second"
    assert ManualDataSource().detail() == "1 day written"


def test_blank_content_deletes_entry() -> None:
    save_entry(DAY, "did things", NOON)
    assert save_entry(DAY, "  \n", NOON) is None
    assert get_entry(DAY) is None


def test_rejects_bad_day_and_long_content() -> None:
    with pytest.raises(InvalidEntryError):
        save_entry("2026-13-01", "x", NOON)
    with pytest.raises(InvalidEntryError):
        save_entry(DAY, "x" * (MAX_CONTENT_CHARS + 1), NOON)


def test_feed_keeps_entries_inside_window() -> None:
    save_entry(DAY, "# Shipped manual source\n- wrote tests", NOON)
    save_entry("2026-11-17", "yesterday", NOON - timedelta(days=1))
    window = TimeRange(datetime(2026, 11, 18), datetime(2026, 11, 19))
    [activity] = ManualDataSource().activities(window)
    assert activity.id == f"manual:{DAY}"
    assert activity.title == "Shipped manual source"
    assert "- wrote tests" in activity.summary


def test_entry_title_falls_back_on_bare_heading() -> None:
    assert entry_title("\n\n## Meeting with Bob\nnotes") == "Meeting with Bob"
    assert entry_title("###") == DEFAULT_TITLE


def test_routes_round_trip(client: TestClient) -> None:
    assert client.get(f"/activity/manual/{DAY}").json() is None
    body = {"content": "Wrote docs", "occurred_at": "2026-11-18T11:00:00Z"}
    saved = client.put(f"/activity/manual/{DAY}", json=body).json()
    assert saved["content"] == "Wrote docs"
    assert saved["occurred_at"] == "2026-11-18T11:00:00"
    assert client.get(f"/activity/manual/{DAY}").json()["day"] == DAY
    assert client.delete(f"/activity/manual/{DAY}").status_code == 200
    assert client.get(f"/activity/manual/{DAY}").json() is None
    assert client.get("/activity/manual/nope").status_code == 400
