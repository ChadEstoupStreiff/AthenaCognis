from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import views.notifications
from controllers.activity.agenda_ics import CalendarEvent
from controllers.activity.base import SourceUnavailableError, TimeRange
from controllers.mail import store
from controllers.notifications import (
    defaults,
    digest,
    digest_extras,
    digest_format,
    digest_sources,
)
from controllers.notifications.digest import DigestClock, DigestReport, digest_fields
from controllers.notifications.digest_sources import (
    AgendaBrief,
    AgendaLine,
    MailBrief,
    MailLine,
    TaskBrief,
    TaskLine,
    day_window,
)
from controllers.notifications.dispatcher import NotificationDispatcher
from db.models import (
    CalendarProject,
    CalendarRecord,
    KanbanBoard,
    KanbanColumn,
    KanbanColumnTask,
    MailAccount,
    MailMessage,
    MailSender,
    Project,
    Task,
    TaskHistory,
)
from tests.conftest import SessionFactory

UTC_ZONE = ZoneInfo("UTC")
PARIS = ZoneInfo("Europe/Paris")
DAY = date(2026, 12, 3)
NOW = datetime(2026, 12, 3, 7, 0)
ACCOUNT_ID = "acc"

Sent = list[tuple[str, dict[str, object]]]


def report(
    mail: MailBrief | None = None,
    agenda: AgendaBrief | None = None,
    tasks: TaskBrief | None = None,
) -> DigestReport:
    """
    Build a digest report of DAY in UTC

    Args:
        mail (MailBrief | None): mail, empty when None
        agenda (AgendaBrief | None): agenda, unlinked when None
        tasks (TaskBrief | None): tasks, empty when None
    Returns:
        DigestReport: report
    """
    return DigestReport(
        window=day_window(DAY, UTC_ZONE, NOW),
        zone=UTC_ZONE,
        sections=frozenset(defaults.DIGEST_SECTIONS),
        mail=mail or MailBrief(),
        agenda=agenda or AgendaBrief(),
        tasks=tasks or TaskBrief(),
    )


@pytest.fixture
def digest_db(
    session_factory: SessionFactory, monkeypatch: pytest.MonkeyPatch
) -> SessionFactory:
    """
    Point the digest tasks and the mail store to the test database

    Args:
        session_factory (SessionFactory): test database
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        SessionFactory: session factory
    """
    monkeypatch.setattr(digest_sources, "get_db", session_factory)
    monkeypatch.setattr(digest_extras, "get_db", session_factory)
    monkeypatch.setattr(store, "get_db", session_factory)
    return session_factory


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
    monkeypatch.setattr(digest, "collect", lambda day, zone, now, parts, read: report())
    clock = DigestClock()
    sent: Sent = []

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

    at = time(8, 0)

    def read(key: str) -> object:
        """
        Read no setting

        Args:
            key (str): setting key
        Returns:
            object: None
        """
        return None

    assert not clock.check(datetime(2026, 12, 3, 6, 59), PARIS, at, send, read)
    assert clock.check(datetime(2026, 12, 3, 7, 1), PARIS, at, send, read)
    assert not clock.check(datetime(2026, 12, 3, 7, 2), PARIS, at, send, read)
    assert not clock.check(datetime(2026, 12, 4, 9, 0), PARIS, at, send, read)
    assert [key for key, _ in sent] == ["digest.daily"]


def test_digest_lists_mail_agenda_and_tasks_in_detail() -> None:
    """
    Show counts, top unread senders, timed events, task titles and what comes next

    Returns:
        None
    """
    mail = MailBrief(
        unread=7,
        priority=2,
        others=3,
        flagged=1,
        needs_reply=1,
        new_today=4,
        top=(MailLine("Alice", "Contract renewal", True, True),),
    )
    agenda = AgendaBrief(
        linked=True,
        events=(
            AgendaLine(
                datetime(2026, 12, 3, 9, 30),
                datetime(2026, 12, 3, 10, 0),
                "Standup",
                "Zoom",
            ),
        ),
        all_day=("Holiday",),
    )
    tasks = TaskBrief(
        today=(TaskLine("Send invoice", datetime(2026, 12, 3, 17, 0)),),
        overdue=(TaskLine("Fix bug", datetime(2026, 12, 1, 12, 0)),),
        tomorrow=2,
        next_week=5,
        done_yesterday=3,
    )
    fields = digest_fields(report(mail, agenda, tasks))
    summary = str(fields["summary"])
    assert "📬 Mail — 7 unread (2 priority, 3 others) · 4 new in 24 h" in summary
    assert "↩ 1 waiting for a reply · 🚩 1 flagged" in summary
    assert "• ⭐ Alice — Contract renewal ↩" in summary
    assert "+6 more unread" in summary
    assert "🗓 All day: Holiday" in summary
    assert "• 09:30–10:00 Standup (Zoom)" in summary
    assert "• 17:00 Send invoice" in summary
    assert "🔥 Fix bug (2 day(s) late)" in summary
    assert "Tomorrow: 2 · Next 7 days: 5 · Done yesterday: 3" in summary
    assert fields["events_today"] == 2
    assert fields["tasks_overdue"] == 1


def test_digest_skips_unlinked_agenda_and_keeps_the_full_text() -> None:
    """
    Leave the agenda out without calendars and never crop a long summary

    Returns:
        None
    """
    lines = tuple(MailLine("x" * 80, "y" * 80, False, False) for _ in range(5))
    fields = digest_fields(report(MailBrief(unread=3, top=lines)))
    assert fields["agenda_section"] == ""
    assert "📅" not in str(fields["summary"])
    assert "inbox zero" in digest_format.mail_section(MailBrief())
    long_answer = "\n".join(f"line {index}" for index in range(1_000))
    smart = digest.with_smart_summary(fields, lambda prompt: long_answer)
    assert smart["summary"] == long_answer


def test_digest_reports_an_unreadable_agenda(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Turn a calendar error into an agenda line instead of failing the digest

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """

    class BrokenAgenda:
        """Agenda whose calendar cannot be read."""

        def timed_events(self, window: TimeRange) -> list[CalendarEvent]:
            """
            Fail to read

            Args:
                window (TimeRange): time window
            Returns:
                list[CalendarEvent]: never
            Raises:
                SourceUnavailableError: always
            """
            raise SourceUnavailableError("Nextcloud (cal.x.org): timeout")

    monkeypatch.setattr(digest_sources, "linked_agenda", BrokenAgenda)
    brief = digest_sources.collect_agenda(day_window(DAY, UTC_ZONE, NOW))
    assert brief.linked
    assert "timeout" in digest_format.agenda_section(brief, UTC_ZONE)


def test_digest_collects_tasks_of_the_local_day(digest_db: SessionFactory) -> None:
    """
    Split open tasks into today, overdue (before today), tomorrow and the next week

    Args:
        digest_db (SessionFactory): test database
    Returns:
        None
    """
    with digest_db() as db:
        db.add_all(
            [
                Task(
                    title="Today", end_date=datetime(2026, 12, 3, 17, 0), priority=0.0
                ),
                Task(title="Late", end_date=datetime(2026, 12, 1, 17, 0), priority=0.0),
                Task(title="Soon", end_date=datetime(2026, 12, 4, 9, 0), priority=0.0),
                Task(title="Later", end_date=datetime(2026, 12, 8, 9, 0), priority=0.0),
                Task(
                    title="Done",
                    end_date=datetime(2026, 12, 2, 10, 0),
                    completed=datetime(2026, 12, 2, 15, 0),
                    priority=0.0,
                ),
            ]
        )
        db.commit()
    brief = digest_sources.collect_tasks(day_window(DAY, UTC_ZONE, NOW))
    assert [line.title for line in brief.today] == ["Today"]
    assert [line.title for line in brief.overdue] == ["Late"]
    assert (brief.tomorrow, brief.next_week, brief.done_yesterday) == (1, 2, 1)


def test_digest_collects_unread_mail_priority_first(digest_db: SessionFactory) -> None:
    """
    Count unread mail and list VIP mail before the others

    Args:
        digest_db (SessionFactory): test database
    Returns:
        None
    """
    with digest_db() as db:
        db.add(
            MailAccount(
                id=ACCOUNT_ID,
                label="Me",
                email="me@x.org",
                username="me",
                password="secret",
                imap_host="imap.x.org",
                imap_port=993,
                smtp_host="smtp.x.org",
                smtp_port=465,
            )
        )
        db.add(MailSender(email="boss@x.org", flag="vip"))
        for uid, (sender, subject) in enumerate(
            [("boss@x.org", "Budget"), ("other@x.org", "Hello")]
        ):
            db.add(
                MailMessage(
                    account_id=ACCOUNT_ID,
                    folder="INBOX",
                    uid=uid,
                    sender_email=sender,
                    subject=subject,
                    date=NOW - timedelta(hours=uid + 1),
                    needs_reply=uid == 0,
                )
            )
        db.commit()
    brief = digest_sources.collect_mail(NOW)
    assert (brief.unread, brief.priority, brief.needs_reply, brief.new_today) == (
        2,
        1,
        1,
        2,
    )
    assert [line.subject for line in brief.top] == ["Budget", "Hello"]
    assert brief.top[0].is_priority


def test_resend_queues_the_digest_only_when_routed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Refuse without a listening route, else queue the digest of today

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    app = FastAPI()
    app.include_router(views.notifications.router)
    http = TestClient(app)
    sent: Sent = []
    monkeypatch.setattr(NotificationDispatcher, "read_setting", lambda key: None)
    monkeypatch.setattr(views.notifications, "emit", lambda k, f: sent.append((k, f)))
    monkeypatch.setattr(
        views.notifications,
        "build_digest",
        lambda now, zone, read: {"summary": "Hi"},
    )
    active = {"value": False}
    monkeypatch.setattr(
        NotificationDispatcher,
        "is_active",
        classmethod(lambda cls, key: active["value"]),
    )
    assert http.post("/notifications/digest/send").status_code == 409
    active["value"] = True
    response = http.post("/notifications/digest/send")
    assert response.status_code == 202
    assert response.json() == {"summary": "Hi", "ai_error": ""}
    assert sent == [("digest.daily", {"summary": "Hi"})]


def test_digest_options_follow_the_settings() -> None:
    """
    Keep known parts in display order, fall back to defaults, read the AI switch

    Returns:
        None
    """
    stored: dict[str, object] = {
        defaults.DIGEST_SECTIONS_KEY: ["activity", "mail", "nope"],
        defaults.DIGEST_AI_KEY: True,
    }
    options = digest.read_options(stored.get)
    assert options.sections == frozenset({"mail", "activity"})
    assert options.use_ai
    fallback = digest.read_options(lambda key: None)
    assert fallback.sections == frozenset(defaults.DEFAULT_DIGEST_SECTIONS)
    assert not fallback.use_ai


def test_digest_shows_only_the_picked_parts() -> None:
    """
    Leave unpicked parts empty, and say so when nothing is picked

    Returns:
        None
    """
    picked = digest.DigestReport(
        window=day_window(DAY, UTC_ZONE, NOW),
        zone=UTC_ZONE,
        sections=frozenset({"tasks"}),
        mail=MailBrief(unread=3),
    )
    fields = digest_fields(picked)
    assert fields["mail_section"] == ""
    assert str(fields["summary"]).startswith("✅ Tasks")
    empty = digest.DigestReport(picked.window, UTC_ZONE, frozenset())
    assert digest_fields(empty)["summary"] == digest.NO_SECTION_TEXT


def test_smart_digest_rewrites_and_falls_back_on_ai_failure() -> None:
    """
    Use the AI answer as summary, keep the plain digest when the AI fails

    Returns:
        None
    """
    fields = digest_fields(report(MailBrief(unread=1)))
    prompts: list[str] = []

    def answer(prompt: str) -> str:
        """
        Record the prompt and answer

        Args:
            prompt (str): prompt
        Returns:
            str: briefing
        """
        prompts.append(prompt)
        return "  ☀️ One mail to read.  "

    smart = digest.with_smart_summary(fields, answer)
    assert smart["summary"] == "☀️ One mail to read."
    assert smart["plain_summary"] == fields["summary"]
    assert "📬 Mail — 1 unread" in prompts[0]
    plain = digest.with_smart_summary(fields, lambda prompt: "")
    assert plain["summary"] == fields["summary"]
    assert "empty" in str(plain["ai_error"])


def test_digest_collects_boards_and_yesterday_moves(digest_db: SessionFactory) -> None:
    """
    List the first open cards of each column by priority, and yesterday's moves

    Args:
        digest_db (SessionFactory): test database
    Returns:
        None
    """
    with digest_db() as db:
        db.add(KanbanBoard(id="b", name="Work"))
        db.add_all(
            [
                KanbanColumn(
                    id="c1", board_id="b", name="To do", color="#000", position=1
                ),
                KanbanColumn(
                    id="c2", board_id="b", name="Done", color="#000", position=2
                ),
            ]
        )
        # Six open cards in "To do": shown by priority (Bug 4 first), then due date.
        open_cards = [
            ("low", "Low", 0.0, None),
            ("bug", "Bug", 4.0, None),
            ("high_late", "High later", 2.0, datetime(2026, 12, 9)),
            ("high_soon", "High sooner", 2.0, datetime(2026, 12, 4)),
            ("idea", "Idea", -1.0, None),
            ("medium", "Medium", 1.0, None),
        ]
        db.add_all(
            [
                Task(id=task_id, title=title, priority=level, end_date=due)
                for task_id, title, level, due in open_cards
            ]
        )
        db.add(Task(id="t2", title="B", priority=0.0, completed=NOW))
        db.add_all(
            [
                KanbanColumnTask(column_id="c1", task_id=task_id)
                for task_id, *_ in open_cards
            ]
        )
        db.add(KanbanColumnTask(column_id="c2", task_id="t2"))
        db.add(
            TaskHistory(
                task_id="t2", kind="moved", occurred_at=datetime(2026, 12, 2, 15, 0)
            )
        )
        db.commit()
    brief = digest_extras.collect_boards(day_window(DAY, UTC_ZONE, NOW))
    assert brief.moved_yesterday == 1
    text = digest_extras.boards_section(brief)
    assert text.split("\n")[1:] == [
        "   • Work",
        "      To do (6): Bug, High sooner, High later, Medium +2",
    ]


def test_digest_collects_yesterday_activity(digest_db: SessionFactory) -> None:
    """
    Sum yesterday's hours per project and over the last week

    Args:
        digest_db (SessionFactory): test database
    Returns:
        None
    """
    with digest_db() as db:
        db.add(Project(name="Alpha", color="#000"))
        for record_id, day, hours in [
            ("r1", datetime(2026, 12, 2), 2.5),
            ("r2", datetime(2026, 12, 2), 1.0),
            ("r3", datetime(2026, 11, 30), 4.0),
        ]:
            db.add(
                CalendarRecord(
                    id=record_id, date=day, time_spent=hours, title=f"Work {record_id}"
                )
            )
            db.add(CalendarProject(calendar_id=record_id, project="Alpha"))
        db.commit()
    brief = digest_extras.collect_activity(day_window(DAY, UTC_ZONE, NOW))
    assert (brief.hours, brief.span_hours) == (3.5, 7.5)
    text = digest_extras.activity_section(brief)
    assert "yesterday 3.5 h over 2 entr(y/ies) · last 7 days 7.5 h" in text
    assert "Projects: Alpha 3.5 h" in text
    assert "• Work r1 (2.5 h)" in text


def test_digest_agenda_keeps_only_events_starting_today(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Drop events of yesterday and tomorrow the calendar expansion margin returns

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """

    def event(title: str, start: datetime) -> CalendarEvent:
        """
        Build a one-hour timed event

        Args:
            title (str): title
            start (datetime): naive UTC start
        Returns:
            CalendarEvent: event
        """
        return CalendarEvent(title, title, start, timedelta(hours=1), False, "Cal")

    class MarginAgenda:
        """Agenda returning events around the asked window, like the ICS margin."""

        def timed_events(self, window: TimeRange) -> list[CalendarEvent]:
            """
            Return yesterday's, today's and tomorrow's events

            Args:
                window (TimeRange): time window
            Returns:
                list[CalendarEvent]: events
            """
            return [
                event("Yesterday RDV", datetime(2026, 12, 2, 15, 0)),
                event("Late overlap", datetime(2026, 12, 2, 23, 30)),
                event("Today RDV", datetime(2026, 12, 3, 10, 0)),
                event("Tomorrow RDV", datetime(2026, 12, 4, 9, 0)),
            ]

        def all_day_titles(self, day: date) -> tuple[str, ...]:
            """
            No all-day event

            Args:
                day (date): day
            Returns:
                tuple[str, ...]: none
            """
            return ()

    monkeypatch.setattr(digest_sources, "linked_agenda", MarginAgenda)
    brief = digest_sources.collect_agenda(day_window(DAY, UTC_ZONE, NOW))
    assert [line.title for line in brief.events] == ["Today RDV"]


def test_smart_digest_passes_the_user_instruction() -> None:
    """
    Add the user's instruction to the prompt only when set, read from the settings

    Returns:
        None
    """
    fields = digest_fields(report(MailBrief(unread=1)))
    prompts: list[str] = []

    def answer(prompt: str) -> str:
        """
        Record the prompt

        Args:
            prompt (str): prompt
        Returns:
            str: briefing
        """
        prompts.append(prompt)
        return "ok"

    digest.with_smart_summary(fields, answer, "Answer in French, tutoie-moi")
    digest.with_smart_summary(fields, answer)
    assert "instruction for this briefing" in prompts[0]
    assert "Answer in French, tutoie-moi" in prompts[0]
    assert "instruction for this briefing" not in prompts[1]
    stored: dict[str, object] = {
        defaults.DIGEST_AI_INSTRUCTION_KEY: "  Be\n  brief  " + "x" * 2_000
    }
    instruction = digest.read_options(stored.get).ai_instruction
    assert instruction.startswith("Be brief x")
    assert len(instruction) == 1_000
