from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from controllers.activity import registry
from controllers.activity.base import SourceDescriptor
from controllers.ActivityGenerationManager import ActivityGenerationManager
from controllers.notifications import digest_activity
from controllers.notifications.digest_sources import DigestContext, day_window
from db.models import ActivityGenerationTask, ManualActivity, TaskStateEnum
from tests.conftest import SessionFactory

UTC_ZONE = ZoneInfo("UTC")
DAY = date(2026, 12, 3)
NOW = datetime(2026, 12, 3, 7, 0)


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


def test_summary_part_reads_yesterdays_note(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Show yesterday's generated note as plain text, or say it is missing

    Args:
        tmp_path (Path): temporary folder
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    note = tmp_path / "note.md"
    monkeypatch.setattr(ActivityGenerationManager, "root", tmp_path)
    monkeypatch.setattr(
        "controllers.activity.generation.stored_note_path",
        lambda root, span, day: note if day == "2026-12-02" else tmp_path / "none.md",
    )
    assert "not generated yet" in digest_activity.activity_summary_section(context())
    note.write_text("# Day\n- **Shipped** the [digest](http://x)\n", encoding="utf-8")
    text = digest_activity.activity_summary_section(context())
    assert text == "🧠 Yesterday's summary\n   Day Shipped the digest"


def test_status_part_counts_recent_days(
    session_factory: SessionFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Count generated and failed days of the last week, with failure reasons

    Args:
        session_factory (SessionFactory): test database (views.activity_generation)
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    monkeypatch.setattr(
        ActivityGenerationManager, "is_alive", classmethod(lambda c: True)
    )
    with session_factory() as db:
        db.add(
            ActivityGenerationTask(
                file="daily/2026-12-02", added=NOW, state=TaskStateEnum.COMPLETED
            )
        )
        db.add(
            ActivityGenerationTask(
                file="daily/2026-12-01",
                added=NOW,
                state=TaskStateEnum.FAILED,
                result="Provider timeout",
            )
        )
        db.commit()
    text = digest_activity.activity_status_section(context())
    assert "1 generated · 1 failed" in text
    assert "• 2026-12-01: Provider timeout" in text
    assert "daemon stopped" not in text


def test_journal_part_tells_whether_yesterday_was_written(
    session_factory: SessionFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Count the words of yesterday's journal entry

    Args:
        session_factory (SessionFactory): test database
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    monkeypatch.setattr(digest_activity, "get_db", session_factory)
    assert "not written yet" in digest_activity.activity_journal_section(context())
    with session_factory() as db:
        db.add(
            ManualActivity(
                day="2026-12-02",
                occurred_at=NOW,
                content="Wrote **three** words",
                updated_at=NOW,
            )
        )
        db.commit()
    assert "(3 words)" in digest_activity.activity_journal_section(context())


def test_sources_part_lists_active_and_disabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Name the active and turned off sources

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """

    class FakeSource:
        """Source with a fixed state."""

        def __init__(self, label: str, state: str) -> None:
            """
            Keep the label and state

            Args:
                label (str): label
                state (str): state
            """
            self.descriptor = SourceDescriptor(label.lower(), label, "pi pi-x", "")
            self.fixed_state = state

        def state(self) -> str:
            """
            Give the fixed state

            Returns:
                str: state
            """
            return self.fixed_state

    sources = (FakeSource("Mail", "active"), FakeSource("GitHub", "disabled"))
    monkeypatch.setattr(registry, "IMPLEMENTED", sources)
    text = digest_activity.activity_sources_section(context())
    assert text == "🔌 Sources — 1 active · 1 turned off\n   On: Mail\n   Off: GitHub"
