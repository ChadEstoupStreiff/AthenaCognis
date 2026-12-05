from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import views.notifications
from controllers.activity.agenda_ics import CalendarEvent
from controllers.activity.base import SourceUnavailableError, TimeRange
from controllers.notifications import defaults, digest, due_tasks, hooks, inbox
from controllers.notifications.calendar_reminders import CalendarReminders
from controllers.notifications.config import (
    parse_endpoints,
    parse_routes,
)
from controllers.notifications.digest import DigestClock, DigestCounts, digest_fields
from controllers.notifications.events import BUILTIN_BY_KEY, Event
from controllers.notifications.routing import Message, listens_to
from controllers.notifications.senders import deliver
from controllers.notifications.system_checks import DiskWatch, UpdateWatch
from controllers.update_check import UpdateStatus
from db.models import Task
from tests.conftest import SessionFactory

UTC_ZONE = ZoneInfo("UTC")
GB = 1024**3

Sent = list[tuple[str, dict[str, object]]]


def recorder(sent: Sent) -> "due_tasks.Emitter":
    """
    Build an emitter appending to a list

    Args:
        sent (Sent): destination list
    Returns:
        due_tasks.Emitter: emitter
    """

    def send(key: str, fields: dict[str, object]) -> None:
        """
        Record one event

        Args:
            key (str): event key
            fields (dict[str, object]): fields
        Returns:
            None
        """
        sent.append((key, fields))

    return send


def test_defaults_route_every_useful_event_to_the_bell() -> None:
    """
    Every default endpoint and route parses, routes reach the bell, noisy events stay off

    Returns:
        None
    """
    routes = parse_routes(defaults.DEFAULT_ROUTES)
    endpoint_ids = {
        endpoint.id for endpoint in parse_endpoints(defaults.DEFAULT_ENDPOINTS)
    }
    assert len(routes) == len(defaults.DEFAULT_ROUTES)
    assert all(set(route.endpoints) <= endpoint_ids for route in routes)
    heard = {key for key in BUILTIN_BY_KEY if any(listens_to(r, key) for r in routes)}
    assert heard == set(BUILTIN_BY_KEY) - {
        "notification.test",
        "mail.rule_matched",
        "job.completed",
    }


def test_app_endpoint_writes_to_the_bell() -> None:
    """
    Deliver the app kind through the bell writer

    Returns:
        None
    """
    stored: list[tuple[str, str, str, str]] = []
    endpoint = parse_endpoints(defaults.DEFAULT_ENDPOINTS)[0]

    def bell(event: str, title: str, body: str, priority: str) -> None:
        """
        Record a bell message

        Args:
            event (str): event key
            title (str): title
            body (str): body
            priority (str): priority
        Returns:
            None
        """
        stored.append((event, title, body, priority))

    deliver(endpoint, Message("T", "B", "high"), Event("task.due"), bell=bell)
    assert stored == [("task.due", "T", "B", "high")]


@pytest.fixture
def bell_db(
    session_factory: SessionFactory, monkeypatch: pytest.MonkeyPatch
) -> SessionFactory:
    """
    Point the bell, the task checks and the digest to the test database

    Args:
        session_factory (SessionFactory): test database
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        SessionFactory: session factory
    """
    for module in (inbox, due_tasks, digest):
        monkeypatch.setattr(module, "get_db", session_factory)
    return session_factory


def test_bell_inbox_lists_marks_read_and_clears(bell_db: SessionFactory) -> None:
    """
    Serve the bell: newest first, unread count, mark read, clear

    Args:
        bell_db (SessionFactory): test database
    Returns:
        None
    """
    inbox.store("task.due", "First", "", "normal")
    inbox.store("job.failed", "Second", "", "high")
    app = FastAPI()
    app.include_router(views.notifications.router)
    http = TestClient(app)
    page = http.get("/notifications/inbox").json()
    assert page["unread"] == 2
    assert [item["title"] for item in page["items"]] == ["Second", "First"]
    newer = http.get(f"/notifications/inbox?after_id={page['items'][1]['id']}").json()
    assert [item["title"] for item in newer["items"]] == ["Second"]
    http.post("/notifications/inbox/read", json={"ids": [page["items"][0]["id"]]})
    assert http.get("/notifications/inbox").json()["unread"] == 1
    http.post("/notifications/inbox/read", json={})
    assert http.get("/notifications/inbox").json()["unread"] == 0
    http.delete("/notifications/inbox")
    assert http.get("/notifications/inbox").json()["items"] == []


def test_tasks_due_soon_enter_the_lead_window_once(bell_db: SessionFactory) -> None:
    """
    Warn about a task when its end date enters the lead window, once

    Args:
        bell_db (SessionFactory): test database
    Returns:
        None
    """
    start = datetime(2026, 12, 3, 9, 0)
    with bell_db() as db:
        db.add(
            Task(title="Report", end_date=start + timedelta(minutes=61), priority=0.0)
        )
        db.commit()
    sent: Sent = []
    lead = timedelta(minutes=60)
    tick = start + timedelta(minutes=1)
    assert due_tasks.report_due_soon(start, tick, lead, recorder(sent)) == 1
    assert sent[0][0] == "task.due_soon"
    assert sent[0][1]["minutes"] == 60
    later = tick + timedelta(minutes=1)
    assert due_tasks.report_due_soon(tick, later, lead, recorder(sent)) == 0
    assert due_tasks.report_due_soon(start, tick, timedelta(0), recorder(sent)) == 0


def test_calendar_reminders_announce_each_occurrence_once() -> None:
    """
    Remind timed events within the lead time once, in the user's zone

    Args:
        None
    Returns:
        None
    """
    now = datetime(2026, 12, 3, 9, 0)
    meeting = CalendarEvent(
        "uid-1",
        "Standup",
        now + timedelta(minutes=10),
        timedelta(minutes=15),
        False,
        "Work",
    )
    asked: list[TimeRange] = []

    def read(window: TimeRange) -> list[CalendarEvent]:
        """
        Answer the meeting

        Args:
            window (TimeRange): asked window
        Returns:
            list[CalendarEvent]: events
        """
        asked.append(window)
        return [meeting]

    reminders = CalendarReminders()
    sent: Sent = []
    paris = ZoneInfo("Europe/Paris")
    lead = timedelta(minutes=15)
    assert reminders.check(now, lead, paris, read, recorder(sent)) == 1
    assert sent[0][1] == {
        "title": "Standup",
        "start": "10:10",
        "minutes": 10,
        "location": "",
        "calendar": "Work",
    }
    assert (
        reminders.check(now + timedelta(minutes=1), lead, paris, read, recorder(sent))
        == 0
    )
    assert asked[0] == TimeRange(now, now + lead)


def test_calendar_reminders_survive_an_unreadable_agenda() -> None:
    """
    Log and skip when a calendar cannot be read

    Returns:
        None
    """

    def broken(window: TimeRange) -> list[CalendarEvent]:
        """
        Fail like an unreachable calendar

        Args:
            window (TimeRange): asked window
        Returns:
            list[CalendarEvent]: never
        Raises:
            SourceUnavailableError: always
        """
        raise SourceUnavailableError("down")

    now = datetime(2026, 12, 3, 9, 0)
    lead = timedelta(minutes=15)
    assert CalendarReminders().check(now, lead, UTC_ZONE, broken, recorder([])) == 0


def test_update_watch_announces_each_new_version_once() -> None:
    """
    Announce when behind, again only when further behind, re-arm when up to date

    Returns:
        None
    """
    statuses = iter(
        [
            UpdateStatus("behind", 2, "abc", "main", "", 0.0),
            UpdateStatus("behind", 2, "abc", "main", "", 0.0),
            UpdateStatus("behind", 3, "abc", "main", "", 0.0),
            UpdateStatus("up_to_date", 0, "def", "main", "", 0.0),
        ]
    )
    watch = UpdateWatch()
    sent: Sent = []
    results = [watch.check(lambda: next(statuses), recorder(sent)) for _ in range(4)]
    assert results == [True, False, True, False]
    assert sent[0] == ("update.available", {"behind_by": 2, "branch": "main"})


def test_disk_watch_alerts_on_crossing_only() -> None:
    """
    Alert once above the threshold, re-arm below it

    Returns:
        None
    """
    levels = iter([95, 96, 50, 92])

    def usage(root: Path) -> tuple[int, int, int]:
        """
        Fake disk usage in percent of 100 GB

        Args:
            root (Path): mount
        Returns:
            tuple[int, int, int]: total, used, free bytes
        """
        used = next(levels)
        return 100 * GB, used * GB, (100 - used) * GB

    watch = DiskWatch()
    sent: Sent = []
    results = [watch.check(90, recorder(sent), usage) for _ in range(4)]
    assert results == [True, False, False, True]
    assert sent[0] == ("system.disk_low", {"used_percent": 95, "free_gb": 5.0})


def test_digest_goes_once_a_day_within_its_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Send at the digest time (local), once per day, not long after it

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    monkeypatch.setattr(
        digest, "collect", lambda day, zone, now: DigestCounts(4, 1, 2, 0)
    )
    clock = DigestClock()
    sent: Sent = []
    paris = ZoneInfo("Europe/Paris")
    at = time(8, 0)
    assert not clock.check(datetime(2026, 12, 3, 6, 59), paris, at, recorder(sent))
    assert clock.check(datetime(2026, 12, 3, 7, 1), paris, at, recorder(sent))
    assert not clock.check(datetime(2026, 12, 3, 7, 2), paris, at, recorder(sent))
    assert not clock.check(datetime(2026, 12, 4, 9, 0), paris, at, recorder(sent))
    assert sent[0][1]["summary"] == (
        "📬 4 unread mail (1 priority)\n✅ 2 task(s) due today"
    )


def test_digest_counts_tasks_of_the_local_day(bell_db: SessionFactory) -> None:
    """
    Count open tasks due today and overdue ones

    Args:
        bell_db (SessionFactory): test database
    Returns:
        None
    """
    now = datetime(2026, 12, 3, 9, 0)
    with bell_db() as db:
        db.add_all(
            [
                Task(
                    title="Today", end_date=datetime(2026, 12, 3, 17, 0), priority=0.0
                ),
                Task(title="Late", end_date=datetime(2026, 12, 1, 17, 0), priority=0.0),
                Task(
                    title="Done",
                    end_date=datetime(2026, 12, 3, 10, 0),
                    completed=now,
                    priority=0.0,
                ),
            ]
        )
        db.commit()
    assert digest.count_tasks(date(2026, 12, 3), UTC_ZONE, now) == (1, 1)
    fields = digest_fields(date(2026, 12, 3), DigestCounts(0, 0, 1, 1))
    assert "1 overdue task(s)" in str(fields["summary"])
    assert digest.parse_time("7:30", time(8, 0)) == time(7, 30)
    assert digest.parse_time("25:00", time(8, 0)) == time(8, 0)


def test_hooks_emit_activity_events_and_one_sync_alert_per_outage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Add activity events to activity jobs, and stay quiet on repeated sync failures

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    sent: list[str] = []
    monkeypatch.setattr(hooks, "emit", lambda key, fields=None: sent.append(key))
    monkeypatch.setattr(
        hooks.NotificationDispatcher, "is_active", classmethod(lambda c, k: True)
    )
    monkeypatch.setattr(hooks, "_account_label", lambda account_id: account_id)
    monkeypatch.setattr(hooks, "_failing_accounts", set())
    hooks.job_finished("ACTIVITY", "day:2026-12-03", False, "Generated summary note.")
    hooks.job_finished("OCR", "a.pdf", True, "boom")
    hooks.sync_failed("acc", "timeout")
    hooks.sync_failed("acc", "timeout")
    hooks.sync_succeeded("acc")
    hooks.sync_failed("acc", "timeout")
    assert sent == [
        "activity.generated",
        "job.completed",
        "job.failed",
        "mail.sync_failed",
        "mail.sync_failed",
    ]
