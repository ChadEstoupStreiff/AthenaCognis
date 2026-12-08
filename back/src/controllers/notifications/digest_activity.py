"""Activity digest parts: yesterday's generated summary, generation status, journal, sources."""

import re
from datetime import date, timedelta

from controllers.activity.generation_status import DayStatus
from controllers.activity.off_days import DAY_FORMAT
from controllers.notifications.digest_sources import DigestContext
from controllers.notifications.digest_text import BULLET, INDENT, MAX_LISTED, shorten
from db import get_db
from db.models import ManualActivity

STATUS_SPAN_DAYS = 7
MAX_SUMMARY_CHARS = 600
MAX_REASON_CHARS = 90
ACTIVE_STATE = "active"
DISABLED_STATE = "disabled"
# Markdown marks dropped from the generated note (headings, emphasis, list bullets, links).
MARKDOWN_MARKS = re.compile(
    r"(^#+\s*|[*_`>]|^\s*[-+]\s+|\[([^\]]*)\]\([^)]*\))", re.MULTILINE
)


def yesterday_of(context: DigestContext) -> date:
    """
    Local day before the digest day

    Args:
        context (DigestContext): digest context
    Returns:
        date: yesterday
    """
    return context.window.day - timedelta(days=1)


def plain_markdown(text: str) -> str:
    """
    Turn a Markdown note into one line of plain text

    Args:
        text (str): Markdown
    Returns:
        str: text without marks, whitespace collapsed
    """
    return " ".join(MARKDOWN_MARKS.sub(r"\2", text).split())


def read_daily_note(day: date) -> str | None:
    """
    Read the generated daily note of a day

    Args:
        day (date): local day
    Returns:
        str | None: Markdown, None when not generated
    """
    from controllers.activity.generation import stored_note_path
    from controllers.ActivityGenerationManager import ActivityGenerationManager

    path = stored_note_path(
        ActivityGenerationManager.root, "daily", day.strftime(DAY_FORMAT)
    )
    return path.read_text(encoding="utf-8") if path.is_file() else None


def activity_summary_section(context: DigestContext) -> str:
    """
    Part with the start of yesterday's generated activity summary

    Args:
        context (DigestContext): digest context
    Returns:
        str: section text
    """
    note = read_daily_note(yesterday_of(context))
    if note is None:
        return "🧠 Yesterday's summary — not generated yet (Activity page)"
    text = plain_markdown(note)
    if not text:
        return "🧠 Yesterday's summary — empty"
    return f"🧠 Yesterday's summary\n{INDENT}{shorten(text, MAX_SUMMARY_CHARS)}"


def recent_statuses(context: DigestContext) -> list[DayStatus]:
    """
    Generation status of the last days (yesterday back), newest first

    Args:
        context (DigestContext): digest context
    Returns:
        list[DayStatus]: one status per day
    """
    from controllers.activity.generation_schedule import SKIPPED_SETTING
    from controllers.activity.generation_status import day_statuses
    from controllers.activity.off_days import read_rules, read_skipped
    from views.activity_generation import latest_runs

    yesterday = yesterday_of(context)
    days = [yesterday - timedelta(days=offset) for offset in range(STATUS_SPAN_DAYS)]
    skipped = read_skipped(context.read(SKIPPED_SETTING))
    return day_statuses(days, latest_runs(days), skipped, read_rules(context.read))


def _status_counts(statuses: list[DayStatus]) -> dict[str, int]:
    """
    Count generated, failed, missing and off days

    Args:
        statuses (list[DayStatus]): day statuses
    Returns:
        dict[str, int]: count per label
    """
    return {
        "generated": sum(s.state == "generated" for s in statuses),
        "failed": sum(s.state == "failed" for s in statuses),
        "missing": sum(s.state is None and s.off is None for s in statuses),
        "off": sum(s.state is None and s.off is not None for s in statuses),
    }


def activity_status_section(context: DigestContext) -> str:
    """
    Part telling which recent working days were generated, failed or are missing

    Args:
        context (DigestContext): digest context
    Returns:
        str: section text
    """
    from controllers.ActivityGenerationManager import ActivityGenerationManager

    statuses = recent_statuses(context)
    counts = _status_counts(statuses)
    head = (
        f"🔁 Generation — last {STATUS_SPAN_DAYS} days: {counts['generated']} generated"
        f" · {counts['failed']} failed · {counts['missing']} missing"
        f" · {counts['off']} off"
    )
    lines = [head]
    if not ActivityGenerationManager.is_alive():
        lines.append(f"{INDENT}⚠️ Generation daemon stopped: restart the backend")
    lines += [
        f"{BULLET}{s.day}: {shorten(s.reason or 'failed', MAX_REASON_CHARS)}"
        for s in statuses
        if s.state == "failed"
    ][:MAX_LISTED]
    return "\n".join(lines)


def activity_journal_section(context: DigestContext) -> str:
    """
    Part telling whether yesterday's journal (Manual source) was written

    Args:
        context (DigestContext): digest context
    Returns:
        str: section text
    """
    day = yesterday_of(context).strftime(DAY_FORMAT)
    with get_db() as db:
        entry = db.get(ManualActivity, day)
        words = len(plain_markdown(entry.content).split()) if entry else 0
    if not words:
        return "✍️ Journal — yesterday not written yet (Activity → Manual)"
    return f"✍️ Journal — yesterday written ({words} words)"


def activity_sources_section(context: DigestContext) -> str:
    """
    Part listing the Activity sources turned on and off

    Args:
        context (DigestContext): digest context (unused: live state)
    Returns:
        str: section text
    """
    from controllers.activity.registry import IMPLEMENTED

    states = [(source.descriptor.label, source.state()) for source in IMPLEMENTED]
    active = [label for label, state in states if state == ACTIVE_STATE]
    disabled = [label for label, state in states if state == DISABLED_STATE]
    lines = [f"🔌 Sources — {len(active)} active · {len(disabled)} turned off"]
    if active:
        lines.append(f"{INDENT}On: {', '.join(active)}")
    if disabled:
        lines.append(f"{INDENT}Off: {', '.join(disabled)}")
    return "\n".join(lines)
