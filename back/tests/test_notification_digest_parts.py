from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from controllers.daily_text import DailyText, DailyTextError
from controllers.mail import store
from controllers.notifications import digest, digest_more, digest_system
from controllers.notifications.digest_sources import DigestContext, day_window
from controllers.update_check import UpdateStatus
from db.models import (
    AiUsage,
    MailAccount,
    MailMessage,
    MailOutgoing,
    Note,
    OCRTask,
    Project,
    Task,
    TaskStateEnum,
)
from tests.conftest import SessionFactory

UTC_ZONE = ZoneInfo("UTC")
DAY = date(2026, 12, 3)
NOW = datetime(2026, 12, 3, 7, 0)
YESTERDAY_NOON = datetime(2026, 12, 2, 12, 0)
ACCOUNT_ID = "acc"


def context(settings: dict[str, object] | None = None) -> DigestContext:
    """
    Digest context of DAY in UTC

    Args:
        settings (dict[str, object] | None): stored settings, none when None
    Returns:
        DigestContext: context
    """
    stored = settings or {}
    return DigestContext(day_window(DAY, UTC_ZONE, NOW), UTC_ZONE, stored.get)


@pytest.fixture
def parts_db(
    session_factory: SessionFactory, monkeypatch: pytest.MonkeyPatch
) -> SessionFactory:
    """
    Point the digest parts and the mail store to the test database, with one account

    Args:
        session_factory (SessionFactory): test database
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        SessionFactory: session factory
    """
    for module in (digest_more, digest_system, store):
        monkeypatch.setattr(module, "get_db", session_factory)
    with session_factory() as db:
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
        db.commit()
    return session_factory


def test_reply_part_lists_mail_waiting_for_an_answer(parts_db: SessionFactory) -> None:
    """
    List recent mail marked as needing a reply, with its age

    Args:
        parts_db (SessionFactory): test database
    Returns:
        None
    """
    with parts_db() as db:
        for uid, needs in enumerate([True, False]):
            db.add(
                MailMessage(
                    account_id=ACCOUNT_ID,
                    folder="INBOX",
                    uid=uid,
                    sender_email="boss@x.org",
                    sender_name="Boss",
                    subject=f"Question {uid}",
                    date=datetime(2026, 12, 1, 9, 0),
                    needs_reply=needs,
                )
            )
        db.commit()
    text = digest_more.reply_section(context())
    assert text.startswith("↩️ To answer — 1 mail(s)")
    assert "• Boss — Question 0 (1 d)" in text


def test_outbox_part_lists_scheduled_and_failed_sends(parts_db: SessionFactory) -> None:
    """
    Show today's scheduled sends with their time and failed ones

    Args:
        parts_db (SessionFactory): test database
    Returns:
        None
    """
    with parts_db() as db:
        db.add_all(
            [
                MailOutgoing(
                    account_id=ACCOUNT_ID,
                    subject="Report",
                    created=NOW,
                    send_at=datetime(2026, 12, 3, 9, 30),
                ),
                MailOutgoing(
                    account_id=ACCOUNT_ID, subject="Oops", created=NOW, state="failed"
                ),
            ]
        )
        db.commit()
    text = digest_more.outbox_section(context())
    assert "1 scheduled today · 1 failed" in text
    assert "• 09:30 Report" in text
    assert "⚠️ Oops" in text


def test_week_part_groups_deadlines_per_day(parts_db: SessionFactory) -> None:
    """
    List open tasks due after today, one line per day

    Args:
        parts_db (SessionFactory): test database
    Returns:
        None
    """
    with parts_db() as db:
        db.add_all(
            [
                Task(title="Today", end_date=datetime(2026, 12, 3, 17), priority=0.0),
                Task(title="Fri A", end_date=datetime(2026, 12, 4, 9), priority=0.0),
                Task(title="Fri B", end_date=datetime(2026, 12, 4, 15), priority=0.0),
                Task(title="Far", end_date=datetime(2026, 12, 20, 9), priority=0.0),
            ]
        )
        db.commit()
    text = digest_more.week_section(context())
    assert "2 deadline(s)" in text
    assert "• Fri 04: Fri A, Fri B" in text
    assert "Today" not in text.split("\n", 1)[1]


def test_projects_part_lists_open_todos(parts_db: SessionFactory) -> None:
    """
    Count open to-dos per project and skip finished ones

    Args:
        parts_db (SessionFactory): test database
    Returns:
        None
    """
    with parts_db() as db:
        db.add(
            Project(
                name="Alpha",
                color="#000",
                todo='[{"task": "Call", "done": false}, {"task": "Mail", "done": true}]',
            )
        )
        db.add(Project(name="Beta", color="#000", todo="not json"))
        db.commit()
    text = digest_more.projects_section(context())
    assert "1 open to-do(s) in 1 project(s)" in text
    assert "• Alpha: Call" in text


def test_notes_part_lists_notes_of_yesterday(parts_db: SessionFactory) -> None:
    """
    List the file names of notes written yesterday

    Args:
        parts_db (SessionFactory): test database
    Returns:
        None
    """
    with parts_db() as db:
        db.add(Note(file="/shared/docs/plan.md", date=YESTERDAY_NOON, note="x"))
        db.add(Note(file="/shared/old.md", date=datetime(2026, 11, 1), note="x"))
        db.commit()
    text = digest_more.notes_section(context())
    assert text == "📝 Notes — 1 written yesterday\n   • plan.md"


def test_jobs_and_ai_usage_parts_count_yesterday(parts_db: SessionFactory) -> None:
    """
    Count waiting and failed jobs, and sum yesterday's AI tokens per feature

    Args:
        parts_db (SessionFactory): test database
    Returns:
        None
    """
    with parts_db() as db:
        db.add(OCRTask(file="a.pdf", added=NOW, state=TaskStateEnum.PENDING))
        db.add(
            OCRTask(
                file="b.pdf",
                added=NOW,
                state=TaskStateEnum.FAILED,
                completed=YESTERDAY_NOON,
            )
        )
        db.add(
            AiUsage(
                created=YESTERDAY_NOON,
                provider="p",
                model="m",
                feature="chat",
                input_tokens=1_500,
                output_tokens=500,
                estimated=False,
            )
        )
        db.commit()
    jobs = digest_system.jobs_section(context())
    assert "1 waiting · 1 failed yesterday" in jobs
    assert "OCR 1 (1 failed)" in jobs
    usage = digest_system.ai_usage_section(context())
    assert "1 request(s) yesterday · 1.5k in / 500 out tokens" in usage
    assert "By feature: chat 2.0k" in usage


def test_system_part_shows_disk_and_update(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Show the used disk share and the update state

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    from controllers import update_check

    status = UpdateStatus("behind", 3, "abc", "main", "", 0.0)
    monkeypatch.setattr(update_check.UPDATE_CHECKER, "status", lambda: status)
    assert digest_system.disk_line(lambda root: (100, 42, 58)) == "   • Disk: 42% used"
    assert "3 new change(s)" in digest_system.update_line()


def test_daily_text_part_uses_home_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Fetch the text of the day of the Home kind and language; skip it when offline

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    import views.daily_text

    asked: list[tuple[str, str]] = []

    def fake_get(kind: str, language: str, day: date, keys: object) -> DailyText:
        """
        Answer a fixed quote

        Args:
            kind (str): kind
            language (str): language
            day (date): day
            keys (object): API keys
        Returns:
            DailyText: quote
        """
        asked.append((kind, language))
        return DailyText("Carpe diem", "Horace", "test")

    monkeypatch.setattr(views.daily_text.cache, "get", fake_get)
    monkeypatch.setattr(views.daily_text, "provider_keys", dict)
    settings: dict[str, object] = {
        "home_daily_text_kind": "greeting",
        "home_daily_text_language": "fr",
    }
    assert digest_system.daily_text_section(context(settings)) == (
        "💬 Carpe diem — Horace"
    )
    assert asked == [("quote", "fr")]

    def offline(*args: object) -> DailyText:
        """
        Fail like an unreachable provider

        Args:
            *args (object): ignored
        Returns:
            DailyText: never
        Raises:
            DailyTextError: always
        """
        raise DailyTextError("offline")

    monkeypatch.setattr(views.daily_text.cache, "get", offline)
    assert digest_system.daily_text_section(context()) == ""


def test_failing_part_becomes_a_warning_line(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Keep the digest when one extra part raises

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """

    def broken(part_context: DigestContext) -> str:
        """
        Fail like an unreadable disk

        Args:
            part_context (DigestContext): digest context
        Returns:
            str: never
        Raises:
            OSError: always
        """
        raise OSError("boom")

    monkeypatch.setattr(digest, "EXTRA_PARTS", {"system": broken})
    assert digest.extra_text("system", context()) == "⚠️ System — unavailable"
