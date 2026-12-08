"""Plain-text sections of the morning digest: mail, agenda, tasks."""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from controllers.notifications.digest_sources import (
    AgendaBrief,
    AgendaLine,
    DayWindow,
    MailBrief,
    MailLine,
    TaskBrief,
    TaskLine,
)
from controllers.notifications.digest_text import (
    BULLET,
    INDENT,
    MAX_LISTED,
    more_line,
    shorten,
)

CLOCK_FORMAT = "%H:%M"
MAX_SUBJECT_CHARS = 70
MAX_TITLE_CHARS = 80
MAX_ALL_DAY_CHARS = 120


def to_local(moment: datetime, zone: ZoneInfo) -> datetime:
    """
    Convert a naive UTC moment to naive local time

    Args:
        moment (datetime): naive UTC moment
        zone (ZoneInfo): user zone
    Returns:
        datetime: naive local moment
    """
    return moment.replace(tzinfo=UTC).astimezone(zone).replace(tzinfo=None)


def _mail_item(line: MailLine) -> str:
    """
    Format one unread message

    Args:
        line (MailLine): message
    Returns:
        str: bullet line
    """
    star = "⭐ " if line.is_priority else ""
    reply = " ↩" if line.needs_reply else ""
    subject = shorten(line.subject, MAX_SUBJECT_CHARS)
    return f"{BULLET}{star}{shorten(line.sender, MAX_SUBJECT_CHARS)} — {subject}{reply}"


def mail_section(mail: MailBrief) -> str:
    """
    Mail part of the digest

    Args:
        mail (MailBrief): mail
    Returns:
        str: section text
    """
    if mail.unread == 0:
        return "📬 Mail — inbox zero, nothing unread"
    head = (
        f"📬 Mail — {mail.unread} unread ({mail.priority} priority, "
        f"{mail.others} others) · {mail.new_today} new in 24 h"
    )
    extras = [f"↩ {mail.needs_reply} waiting for a reply"] if mail.needs_reply else []
    extras += [f"🚩 {mail.flagged} flagged"] if mail.flagged else []
    lines = [head] + ([INDENT + " · ".join(extras)] if extras else [])
    lines += [_mail_item(line) for line in mail.top]
    lines += more_line(mail.unread, len(mail.top), "unread")
    return "\n".join(lines)


def _agenda_item(line: AgendaLine, zone: ZoneInfo) -> str:
    """
    Format one agenda event

    Args:
        line (AgendaLine): event (naive UTC times)
        zone (ZoneInfo): user zone
    Returns:
        str: bullet line
    """
    start = to_local(line.start, zone).strftime(CLOCK_FORMAT)
    end = to_local(line.end, zone).strftime(CLOCK_FORMAT)
    place = f" ({shorten(line.location, MAX_SUBJECT_CHARS)})" if line.location else ""
    return f"{BULLET}{start}–{end} {shorten(line.title, MAX_TITLE_CHARS)}{place}"


def agenda_section(agenda: AgendaBrief, zone: ZoneInfo) -> str:
    """
    Agenda part of the digest (empty when no calendar is linked)

    Args:
        agenda (AgendaBrief): agenda
        zone (ZoneInfo): user zone
    Returns:
        str: section text
    """
    if not agenda.linked:
        return ""
    if agenda.error:
        return f"📅 Agenda — unreadable: {shorten(agenda.error, MAX_TITLE_CHARS)}"
    if not agenda.events and not agenda.all_day:
        return "📅 Agenda — nothing planned today"
    lines = [f"📅 Agenda — {len(agenda.events)} event(s)"]
    if agenda.all_day:
        lines.append(
            f"{INDENT}🗓 All day: {shorten(', '.join(agenda.all_day), MAX_ALL_DAY_CHARS)}"
        )
    lines += [_agenda_item(line, zone) for line in agenda.events[:MAX_LISTED]]
    lines += more_line(len(agenda.events), MAX_LISTED, "event(s)")
    return "\n".join(lines)


def _overdue_item(line: TaskLine, window: DayWindow) -> str:
    """
    Format one overdue task with how late it is

    Args:
        line (TaskLine): task
        window (DayWindow): local day
    Returns:
        str: bullet line
    """
    days = max(1, (window.start - line.due).days + 1)
    return f"{INDENT}🔥 {shorten(line.title, MAX_TITLE_CHARS)} ({days} day(s) late)"


def tasks_section(tasks: TaskBrief, window: DayWindow, zone: ZoneInfo) -> str:
    """
    Task part of the digest

    Args:
        tasks (TaskBrief): tasks
        window (DayWindow): local day
        zone (ZoneInfo): user zone
    Returns:
        str: section text
    """
    head = f"✅ Tasks — {len(tasks.today)} due today"
    lines = [head + (f" · {len(tasks.overdue)} overdue" if tasks.overdue else "")]
    lines += [
        f"{BULLET}{to_local(line.due, zone).strftime(CLOCK_FORMAT)} "
        f"{shorten(line.title, MAX_TITLE_CHARS)}"
        for line in tasks.today[:MAX_LISTED]
    ]
    lines += more_line(len(tasks.today), MAX_LISTED, "due today")
    lines += [_overdue_item(line, window) for line in tasks.overdue[:MAX_LISTED]]
    lines += more_line(len(tasks.overdue), MAX_LISTED, "overdue")
    lines.append(
        f"{INDENT}Tomorrow: {tasks.tomorrow} · Next 7 days: {tasks.next_week}"
        f" · Done yesterday: {tasks.done_yesterday}"
    )
    return "\n".join(lines)
