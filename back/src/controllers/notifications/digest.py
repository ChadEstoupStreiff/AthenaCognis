"""Morning digest: once a day, the parts the user picked (mail, agenda, tasks, boards,
activity, system...) in one message, optionally rewritten by the AI."""

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy.exc import SQLAlchemyError

from controllers.notifications import defaults
from controllers.notifications import events as ev
from controllers.notifications.digest_activity import (
    activity_journal_section,
    activity_sources_section,
    activity_status_section,
    activity_summary_section,
)
from controllers.notifications.digest_ai import (
    DigestAiError,
    LlmCall,
    ask_digest_llm,
    read_instruction,
    smart_summary,
)
from controllers.notifications.digest_extras import (
    ActivityBrief,
    BoardBrief,
    activity_section,
    boards_section,
    collect_activity,
    collect_boards,
)
from controllers.notifications.digest_format import (
    agenda_section,
    mail_section,
    tasks_section,
    to_local,
)
from controllers.notifications.digest_more import (
    notes_section,
    outbox_section,
    projects_section,
    reply_section,
    week_section,
)
from controllers.notifications.digest_sources import (
    AgendaBrief,
    DayWindow,
    DigestContext,
    MailBrief,
    TaskBrief,
    collect_agenda,
    collect_mail,
    collect_tasks,
    day_window,
)
from controllers.notifications.digest_system import (
    ai_usage_section,
    daily_text_section,
    jobs_section,
    system_section,
)

# A digest missed by more than this (backend down at digest time) is skipped.
SEND_WINDOW = timedelta(minutes=30)
DATE_FORMAT = "%A %d %B"
TIME_PATTERN_PARTS = 2
NO_SECTION_TEXT = "No part selected for the morning digest (Settings → Notifications)."

Emitter = Callable[[str, dict[str, object]], None]
SettingReader = Callable[[str], object]
Part = Callable[[DigestContext], str]

# Parts that gather and format their own text (the others feed counts too).
EXTRA_PARTS: Mapping[str, Part] = {
    "mail_reply": reply_section,
    "outbox": outbox_section,
    "week": week_section,
    "projects": projects_section,
    "notes": notes_section,
    "activity_summary": activity_summary_section,
    "activity_status": activity_status_section,
    "activity_journal": activity_journal_section,
    "activity_sources": activity_sources_section,
    "jobs": jobs_section,
    "ai_usage": ai_usage_section,
    "system": system_section,
    "daily_text": daily_text_section,
}

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class DigestOptions:
    """What the user wants in the digest."""

    sections: frozenset[str] = frozenset(defaults.DEFAULT_DIGEST_SECTIONS)
    use_ai: bool = False
    # User's instruction for the AI rewrite, "" for none.
    ai_instruction: str = ""


@dataclass(frozen=True)
class DigestReport:
    """Everything the digest reports (parts left out stay empty)."""

    window: DayWindow
    zone: ZoneInfo
    sections: frozenset[str]
    mail: MailBrief = field(default_factory=MailBrief)
    agenda: AgendaBrief = field(default_factory=AgendaBrief)
    tasks: TaskBrief = field(default_factory=TaskBrief)
    boards: BoardBrief = field(default_factory=BoardBrief)
    activity: ActivityBrief = field(default_factory=ActivityBrief)
    # Text of the picked EXTRA_PARTS.
    extras: Mapping[str, str] = field(default_factory=dict)


def parse_time(value: object, fallback: time) -> time:
    """
    Read an `HH:MM` setting

    Args:
        value (object): stored value
        fallback (time): time when unset or invalid
    Returns:
        time: time of day
    """
    if not isinstance(value, str):
        return fallback
    parts = value.split(":")
    if len(parts) != TIME_PATTERN_PARTS or not all(part.isdigit() for part in parts):
        return fallback
    try:
        return time(int(parts[0]), int(parts[1]))
    except ValueError:
        return fallback


def read_options(read: SettingReader) -> DigestOptions:
    """
    Read the digest parts, the AI switch and the AI instruction from the settings

    Args:
        read (SettingReader): setting reader
    Returns:
        DigestOptions: options (default parts when the setting is not a list)
    """
    raw = read(defaults.DIGEST_SECTIONS_KEY)
    picked = raw if isinstance(raw, list) else defaults.DEFAULT_DIGEST_SECTIONS
    sections = frozenset(name for name in defaults.DIGEST_SECTIONS if name in picked)
    return DigestOptions(
        sections,
        read(defaults.DIGEST_AI_KEY) is True,
        read_instruction(read(defaults.DIGEST_AI_INSTRUCTION_KEY)),
    )


def extra_text(name: str, context: DigestContext) -> str:
    """
    Text of one extra part; a failing part becomes a warning line, never a lost digest

    Args:
        name (str): part key
        context (DigestContext): digest context
    Returns:
        str: section text
    """
    try:
        return EXTRA_PARTS[name](context)
    # get_setting raises HTTPException when the database fails.
    except (SQLAlchemyError, OSError, ValueError, RuntimeError, HTTPException):
        logger.exception("Digest part %s failed", name)
        return f"⚠️ {name.replace('_', ' ').capitalize()} — unavailable"


def collect(
    day: date,
    zone: ZoneInfo,
    now_utc: datetime,
    sections: frozenset[str],
    read: SettingReader,
) -> DigestReport:
    """
    Gather the data of the picked parts only

    Args:
        day (date): local day
        zone (ZoneInfo): user zone
        now_utc (datetime): naive UTC now
        sections (frozenset[str]): picked parts
        read (SettingReader): setting reader
    Returns:
        DigestReport: data
    """
    window = day_window(day, zone, now_utc)
    context = DigestContext(window, zone, read)
    return DigestReport(
        window=window,
        zone=zone,
        sections=sections,
        mail=collect_mail(now_utc) if "mail" in sections else MailBrief(),
        agenda=collect_agenda(window) if "agenda" in sections else AgendaBrief(),
        tasks=collect_tasks(window) if "tasks" in sections else TaskBrief(),
        boards=collect_boards(window) if "boards" in sections else BoardBrief(),
        activity=(
            collect_activity(window) if "activity" in sections else ActivityBrief()
        ),
        extras={
            name: extra_text(name, context) for name in EXTRA_PARTS if name in sections
        },
    )


def section_texts(report: DigestReport) -> dict[str, str]:
    """
    Text of every part, empty for the parts left out

    Args:
        report (DigestReport): data
    Returns:
        dict[str, str]: "<part>_section" → text, in display order
    """
    formatters: dict[str, Callable[[], str]] = {
        "mail": lambda: mail_section(report.mail),
        "agenda": lambda: agenda_section(report.agenda, report.zone),
        "tasks": lambda: tasks_section(report.tasks, report.window, report.zone),
        "boards": lambda: boards_section(report.boards),
        "activity": lambda: activity_section(report.activity),
    }
    return {
        f"{name}_section": _part_text(name, report, formatters)
        for name in defaults.DIGEST_SECTIONS
    }


def _part_text(
    name: str, report: DigestReport, formatters: Mapping[str, Callable[[], str]]
) -> str:
    """
    Text of one part: formatted brief, extra part text, or empty when not picked

    Args:
        name (str): part key
        report (DigestReport): data
        formatters (Mapping[str, Callable[[], str]]): formatters of the brief parts
    Returns:
        str: section text
    """
    if name not in report.sections:
        return ""
    formatter = formatters.get(name)
    return formatter() if formatter is not None else report.extras.get(name, "")


def digest_fields(report: DigestReport) -> dict[str, object]:
    """
    Event fields of a digest, with ready-to-read sections and summary

    Args:
        report (DigestReport): data
    Returns:
        dict[str, object]: fields of `digest.daily`
    """
    mail, agenda, tasks = report.mail, report.agenda, report.tasks
    sections = section_texts(report)
    summary = "\n\n".join(text for text in sections.values() if text)
    return {
        "date": report.window.day.strftime(DATE_FORMAT),
        "unread_mails": mail.unread,
        "priority_mails": mail.priority,
        "other_mails": mail.others,
        "flagged_mails": mail.flagged,
        "needs_reply": mail.needs_reply,
        "new_mails": mail.new_today,
        "events_today": len(agenda.events) + len(agenda.all_day),
        "tasks_today": len(tasks.today),
        "tasks_overdue": len(tasks.overdue),
        "tasks_tomorrow": tasks.tomorrow,
        "tasks_week": tasks.next_week,
        "tasks_done_yesterday": tasks.done_yesterday,
        "cards_moved_yesterday": report.boards.moved_yesterday,
        "hours_yesterday": round(report.activity.hours, 1),
        **sections,
        "summary": summary or NO_SECTION_TEXT,
    }


def with_smart_summary(
    fields: dict[str, object], llm: LlmCall, instruction: str = ""
) -> dict[str, object]:
    """
    Replace the summary by the AI briefing, keeping the plain one; AI failures keep it

    Args:
        fields (dict[str, object]): digest fields
        llm (LlmCall): prompt → answer
        instruction (str): user's instruction for the AI, "" for none
    Returns:
        dict[str, object]: fields with `summary`, `plain_summary` and `ai_error`
    """
    plain = str(fields["summary"])
    try:
        smart = smart_summary(str(fields["date"]), plain, llm, instruction)
    except DigestAiError as error:
        logger.warning("Smart digest unavailable, plain digest sent: %s", error)
        return {**fields, "plain_summary": plain, "ai_error": str(error)}
    return {**fields, "summary": smart, "plain_summary": plain, "ai_error": ""}


def build_digest(
    now_utc: datetime,
    zone: ZoneInfo,
    read: SettingReader,
    llm: LlmCall | None = None,
) -> dict[str, object]:
    """
    Gather and format the digest of the current local day, as the settings ask

    Args:
        now_utc (datetime): naive UTC now
        zone (ZoneInfo): user zone
        read (SettingReader): setting reader (picked parts, AI switch...)
        llm (LlmCall | None): AI call, the digest model when None
    Returns:
        dict[str, object]: fields of `digest.daily`
    """
    options = read_options(read)
    day = to_local(now_utc, zone).date()
    fields = digest_fields(collect(day, zone, now_utc, options.sections, read))
    if not options.use_ai:
        return fields
    return with_smart_summary(fields, llm or ask_digest_llm, options.ai_instruction)


class DigestClock:
    """Sends the digest once per local day, shortly after the digest time."""

    def __init__(self) -> None:
        """
        Start with no digest sent
        """
        self.last_day: date | None = None

    def is_due(self, now_local: datetime, digest_time: time) -> bool:
        """
        Tell whether the digest of today should go now

        Args:
            now_local (datetime): naive local now
            digest_time (time): digest time of day
        Returns:
            bool: True once per day, within SEND_WINDOW after the digest time
        """
        scheduled = datetime.combine(now_local.date(), digest_time)
        in_window = scheduled <= now_local < scheduled + SEND_WINDOW
        return in_window and self.last_day != now_local.date()

    def check(
        self,
        now_utc: datetime,
        zone: ZoneInfo,
        digest_time: time,
        send: Emitter,
        read: SettingReader,
    ) -> bool:
        """
        Emit `digest.daily` when due

        Args:
            now_utc (datetime): naive UTC now
            zone (ZoneInfo): user zone
            digest_time (time): digest time of day
            send (Emitter): event emitter
            read (SettingReader): setting reader
        Returns:
            bool: True when emitted
        """
        now_local = to_local(now_utc, zone)
        if not self.is_due(now_local, digest_time):
            return False
        self.last_day = now_local.date()
        send(ev.DAILY_DIGEST, build_digest(now_utc, zone, read))
        return True
