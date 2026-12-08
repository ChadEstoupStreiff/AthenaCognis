"""Data of the morning digest: unread mail, today's agenda, open tasks."""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import cast
from zoneinfo import ZoneInfo

from sqlalchemy import ColumnElement, case, func, select
from sqlalchemy.orm import Session

from controllers.activity.base import SourceUnavailableError, TimeRange
from controllers.notifications.calendar_reminders import linked_agenda
from controllers.notifications.digest_text import MAX_LISTED
from db import Task, get_db
from db.models import MailMessage, MailSender

NEW_MAIL_WINDOW = timedelta(hours=24)
WEEK = timedelta(days=7)
ONE_DAY = timedelta(days=1)
HIGH_PRIORITY = "high"
INBOX_VIEW = "inbox"
PRIORITY_VIEW = "priority"
OTHERS_VIEW = "others"
FLAGGED_VIEW = "flagged"

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class DayWindow:
    """Bounds of one local day, as naive UTC."""

    day: date
    start: datetime
    end: datetime
    now: datetime


@dataclass(frozen=True)
class DigestContext:
    """What every digest part may read: the local day, the zone and the settings."""

    window: DayWindow
    zone: ZoneInfo
    read: Callable[[str], object]


@dataclass(frozen=True)
class MailLine:
    """One unread message listed in the digest."""

    sender: str
    subject: str
    is_priority: bool
    needs_reply: bool


@dataclass(frozen=True)
class MailBrief:
    """Unread mail numbers and the most important unread messages."""

    unread: int = 0
    priority: int = 0
    others: int = 0
    flagged: int = 0
    needs_reply: int = 0
    new_today: int = 0
    top: tuple[MailLine, ...] = ()


@dataclass(frozen=True)
class TaskLine:
    """One open task listed in the digest."""

    title: str
    due: datetime


@dataclass(frozen=True)
class TaskBrief:
    """Open tasks due today, overdue ones, and what comes next."""

    today: tuple[TaskLine, ...] = ()
    overdue: tuple[TaskLine, ...] = ()
    tomorrow: int = 0
    next_week: int = 0
    done_yesterday: int = 0


@dataclass(frozen=True)
class AgendaLine:
    """One timed agenda event of the day."""

    start: datetime
    end: datetime
    title: str
    location: str


@dataclass(frozen=True)
class AgendaBrief:
    """Agenda of the day (empty and unlinked when no calendar is linked)."""

    linked: bool = False
    events: tuple[AgendaLine, ...] = ()
    all_day: tuple[str, ...] = ()
    error: str = ""


def to_utc(moment: datetime, zone: ZoneInfo) -> datetime:
    """
    Convert a naive local moment to naive UTC

    Args:
        moment (datetime): naive local moment
        zone (ZoneInfo): user zone
    Returns:
        datetime: naive UTC moment
    """
    return moment.replace(tzinfo=zone).astimezone(UTC).replace(tzinfo=None)


def day_window(day: date, zone: ZoneInfo, now_utc: datetime) -> DayWindow:
    """
    Bounds of a local day as naive UTC

    Args:
        day (date): local day
        zone (ZoneInfo): user zone
        now_utc (datetime): naive UTC now
    Returns:
        DayWindow: day bounds and now
    """
    start = to_utc(datetime.combine(day, time()), zone)
    end = to_utc(datetime.combine(day + ONE_DAY, time()), zone)
    return DayWindow(day, start, end, now_utc)


def _task_lines(rows: list[Task]) -> tuple[TaskLine, ...]:
    """
    Turn task rows into digest lines

    Args:
        rows (list[Task]): tasks with an end date
    Returns:
        tuple[TaskLine, ...]: lines
    """
    # Legacy Column models type attributes as Column[...]: the values are datetimes.
    return tuple(TaskLine(str(row.title), cast(datetime, row.end_date)) for row in rows)


def collect_tasks(window: DayWindow) -> TaskBrief:
    """
    Gather open tasks of the day, overdue ones, upcoming counts and yesterday's work

    Args:
        window (DayWindow): local day
    Returns:
        TaskBrief: tasks
    """
    week_end = window.end + WEEK
    with get_db() as db:
        open_tasks = db.query(Task).filter(Task.completed.is_(None))
        today = open_tasks.filter(
            Task.end_date >= window.start, Task.end_date < window.end
        )
        overdue = open_tasks.filter(Task.end_date < window.start)
        tomorrow = open_tasks.filter(
            Task.end_date >= window.end, Task.end_date < window.end + ONE_DAY
        )
        upcoming = open_tasks.filter(
            Task.end_date >= window.end, Task.end_date < week_end
        )
        done = db.query(Task).filter(
            Task.completed >= window.start - ONE_DAY, Task.completed < window.start
        )
        return TaskBrief(
            today=_task_lines(today.order_by(Task.end_date).all()),
            overdue=_task_lines(overdue.order_by(Task.end_date.desc()).all()),
            tomorrow=tomorrow.count(),
            next_week=upcoming.count(),
            done_yesterday=done.count(),
        )


def _top_unread(session: Session, now_utc: datetime) -> tuple[MailLine, ...]:
    """
    Most important unread inbox messages: priority first, newest first

    Args:
        session (Session): mail store session
        now_utc (datetime): naive UTC now (later-dated mail skipped)
    Returns:
        tuple[MailLine, ...]: up to MAX_LISTED lines
    """
    from controllers.mail import store

    priority = store.priority_column()
    statement = (
        select(MailMessage, priority)
        .outerjoin(MailSender, MailSender.email == MailMessage.sender_email)
        .where(store.view_filter(INBOX_VIEW, priority))
        .where(MailMessage.is_read.is_(False), MailMessage.date <= now_utc)
        .order_by(
            case((priority == HIGH_PRIORITY, 0), else_=1), MailMessage.date.desc()
        )
        .limit(MAX_LISTED)
    )
    rows = session.execute(statement).all()
    return tuple(_mail_line(message, level) for message, level in rows)


def _mail_line(message: MailMessage, level: str) -> MailLine:
    """
    Digest line of one message

    Args:
        message (MailMessage): message
        level (str): computed priority
    Returns:
        MailLine: sender, subject, flags
    """
    subject = message.preview_title or message.subject or "(no subject)"
    return MailLine(
        sender=message.sender_name or message.sender_email,
        subject=subject,
        is_priority=level == HIGH_PRIORITY,
        needs_reply=message.needs_reply is True,
    )


def _inbox_count(session: Session, extra: ColumnElement[bool]) -> int:
    """
    Count unread inbox messages matching one more condition

    Args:
        session (Session): mail store session
        extra (ColumnElement[bool]): SQL condition
    Returns:
        int: count
    """
    from controllers.mail import store

    priority = store.priority_column()
    statement = (
        select(func.count(MailMessage.id))
        .outerjoin(MailSender, MailSender.email == MailMessage.sender_email)
        .where(store.view_filter(INBOX_VIEW, priority))
        .where(MailMessage.is_read.is_(False))
        .where(extra)
    )
    return int(session.scalar(statement) or 0)


def collect_mail(now_utc: datetime) -> MailBrief:
    """
    Gather unread mail counts per view and the most important unread messages

    Args:
        now_utc (datetime): naive UTC now
    Returns:
        MailBrief: mail
    """
    from controllers.mail import store

    with store.session_scope() as session:
        counts = store.view_counts(session, [])
        return MailBrief(
            unread=counts.get(INBOX_VIEW, 0),
            priority=counts.get(PRIORITY_VIEW, 0),
            others=counts.get(OTHERS_VIEW, 0),
            flagged=counts.get(FLAGGED_VIEW, 0),
            needs_reply=_inbox_count(session, MailMessage.needs_reply.is_(True)),
            new_today=_inbox_count(
                session, MailMessage.date >= now_utc - NEW_MAIL_WINDOW
            ),
            top=_top_unread(session, now_utc),
        )


def collect_agenda(window: DayWindow) -> AgendaBrief:
    """
    Gather the agenda of the day; an unreadable calendar becomes an error line

    Args:
        window (DayWindow): local day
    Returns:
        AgendaBrief: agenda
    """
    source = linked_agenda()
    if source is None:
        return AgendaBrief()
    try:
        events = source.timed_events(TimeRange(window.start, window.end))
        all_day = source.all_day_titles(window.day)
    except SourceUnavailableError as error:
        logger.warning("Agenda unreadable for the digest: %s", error)
        return AgendaBrief(linked=True, error=str(error))
    # The calendar expansion adds a margin around the window: keep today's starts only.
    lines = tuple(
        AgendaLine(e.start, e.start + e.duration, e.title, e.location)
        for e in events
        if window.start <= e.start < window.end
    )
    return AgendaBrief(linked=True, events=lines, all_day=all_day)
