"""More digest parts: mail awaiting a reply, outbox, week ahead, project to-dos, notes."""

import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import PurePosixPath
from typing import cast

from sqlalchemy import select

from controllers.notifications.digest_format import (
    CLOCK_FORMAT,
    MAX_SUBJECT_CHARS,
    MAX_TITLE_CHARS,
    to_local,
)
from controllers.notifications.digest_sources import ONE_DAY, DigestContext
from controllers.notifications.digest_text import (
    BULLET,
    INDENT,
    MAX_LISTED,
    more_line,
    shorten,
)
from db import Task, get_db
from db.models import MailMessage, MailOutgoing, Note, Project

# Mail older than this no longer counts as waiting for a reply.
REPLY_WINDOW = timedelta(days=14)
WEEK_DAYS = 7
DAY_FORMAT = "%a %d"
FAILED_STATE = "failed"
MAX_TODOS_SHOWN = 3


@dataclass(frozen=True)
class Titled:
    """One listed item: a title and when it happens (naive UTC)."""

    title: str
    moment: datetime


def _received_days(moment: datetime, now: datetime) -> str:
    """
    Tell how long ago a message arrived

    Args:
        moment (datetime): naive UTC reception
        now (datetime): naive UTC now
    Returns:
        str: "today", "1 d", "5 d"
    """
    days = (now - moment).days
    return "today" if days <= 0 else f"{days} d"


def collect_reply(context: DigestContext) -> list[tuple[str, str, datetime]]:
    """
    List mail the AI marked as needing a reply, newest first

    Args:
        context (DigestContext): digest context
    Returns:
        list[tuple[str, str, datetime]]: sender, subject, reception (naive UTC)
    """
    from controllers.mail import store

    now = context.window.now
    statement = (
        select(MailMessage)
        .where(store.not_trashed(), MailMessage.mailbox == "inbox")
        .where(MailMessage.needs_reply.is_(True))
        .where(MailMessage.date >= now - REPLY_WINDOW, MailMessage.date <= now)
        .order_by(MailMessage.date.desc())
    )
    with store.session_scope() as session:
        rows = session.scalars(statement).all()
        return [
            (
                row.sender_name or row.sender_email,
                row.subject or "(no subject)",
                row.date,
            )
            for row in rows
        ]


def reply_section(context: DigestContext) -> str:
    """
    Part listing mail waiting for a reply

    Args:
        context (DigestContext): digest context
    Returns:
        str: section text
    """
    waiting = collect_reply(context)
    if not waiting:
        return "↩️ To answer — nothing waiting for a reply"
    lines = [f"↩️ To answer — {len(waiting)} mail(s) waiting for a reply"]
    lines += [
        f"{BULLET}{shorten(sender, MAX_SUBJECT_CHARS)} — "
        f"{shorten(subject, MAX_SUBJECT_CHARS)} ({_received_days(date, context.window.now)})"
        for sender, subject, date in waiting[:MAX_LISTED]
    ]
    lines += more_line(len(waiting), MAX_LISTED, "to answer")
    return "\n".join(lines)


def collect_outbox(context: DigestContext) -> tuple[list[Titled], list[str]]:
    """
    Gather mail scheduled to leave today and mail that failed to send

    Args:
        context (DigestContext): digest context
    Returns:
        tuple[list[Titled], list[str]]: scheduled today, failed subjects
    """
    window = context.window
    with get_db() as db:
        rows = db.scalars(select(MailOutgoing).order_by(MailOutgoing.created)).all()
        scheduled = [
            Titled(row.subject or "(no subject)", row.send_at)
            for row in rows
            if row.send_at is not None
            and window.start <= row.send_at < window.end
            and row.state != FAILED_STATE
        ]
        failed = [
            row.subject or "(no subject)" for row in rows if row.state == FAILED_STATE
        ]
    return sorted(scheduled, key=lambda item: item.moment), failed


def outbox_section(context: DigestContext) -> str:
    """
    Part listing today's scheduled sends and failed sends

    Args:
        context (DigestContext): digest context
    Returns:
        str: section text
    """
    scheduled, failed = collect_outbox(context)
    if not scheduled and not failed:
        return "📤 Outbox — nothing scheduled today"
    lines = [f"📤 Outbox — {len(scheduled)} scheduled today · {len(failed)} failed"]
    lines += [
        f"{BULLET}{to_local(item.moment, context.zone).strftime(CLOCK_FORMAT)} "
        f"{shorten(item.title, MAX_SUBJECT_CHARS)}"
        for item in scheduled[:MAX_LISTED]
    ]
    lines += [
        f"{INDENT}⚠️ {shorten(subject, MAX_SUBJECT_CHARS)}"
        for subject in failed[:MAX_LISTED]
    ]
    return "\n".join(lines)


def collect_week(context: DigestContext) -> list[Titled]:
    """
    List open tasks due over the next days (today excluded)

    Args:
        context (DigestContext): digest context
    Returns:
        list[Titled]: tasks, soonest first
    """
    window = context.window
    with get_db() as db:
        rows = (
            db.query(Task)
            .filter(Task.completed.is_(None))
            .filter(Task.end_date >= window.end)
            .filter(Task.end_date < window.end + timedelta(days=WEEK_DAYS))
            .order_by(Task.end_date)
            .all()
        )
        # Legacy Column models type attributes as Column[...]: the values are datetimes.
        return [Titled(str(row.title), cast(datetime, row.end_date)) for row in rows]


def week_section(context: DigestContext) -> str:
    """
    Part listing the coming deadlines, one line per day

    Args:
        context (DigestContext): digest context
    Returns:
        str: section text
    """
    tasks = collect_week(context)
    if not tasks:
        return f"🗓 Week ahead — no deadline in the next {WEEK_DAYS} days"
    per_day: dict[str, list[str]] = defaultdict(list)
    for task in tasks:
        day = to_local(task.moment, context.zone).strftime(DAY_FORMAT)
        per_day[day].append(shorten(task.title, MAX_SUBJECT_CHARS))
    lines = [f"🗓 Week ahead — {len(tasks)} deadline(s) in the next {WEEK_DAYS} days"]
    lines += [f"{BULLET}{day}: {', '.join(titles)}" for day, titles in per_day.items()]
    return "\n".join(lines)


def open_todos(raw: object) -> list[str]:
    """
    Read the open items of a project to-do list (JSON of {task, done})

    Args:
        raw (object): stored JSON text
    Returns:
        list[str]: open item texts, empty when unreadable
    """
    try:
        items = json.loads(raw) if isinstance(raw, str) else []
    except json.JSONDecodeError:
        return []
    if not isinstance(items, list):
        return []
    return [
        str(item.get("task", ""))
        for item in items
        if isinstance(item, dict) and not item.get("done") and item.get("task")
    ]


def projects_section(context: DigestContext) -> str:
    """
    Part listing the projects with open to-do items, most items first

    Args:
        context (DigestContext): digest context (unused: to-dos have no date)
    Returns:
        str: section text
    """
    with get_db() as db:
        todos = {str(row.name): open_todos(row.todo) for row in db.query(Project).all()}
    busy = sorted(
        ((name, items) for name, items in todos.items() if items),
        key=lambda pair: len(pair[1]),
        reverse=True,
    )
    if not busy:
        return "📌 Projects — no open to-do"
    total = sum(len(items) for _, items in busy)
    lines = [f"📌 Projects — {total} open to-do(s) in {len(busy)} project(s)"]
    for name, items in busy[:MAX_LISTED]:
        shown = ", ".join(
            shorten(item, MAX_SUBJECT_CHARS) for item in items[:MAX_TODOS_SHOWN]
        )
        extra = (
            f" +{len(items) - MAX_TODOS_SHOWN}" if len(items) > MAX_TODOS_SHOWN else ""
        )
        lines.append(f"{BULLET}{shorten(name, MAX_TITLE_CHARS)}: {shown}{extra}")
    lines += more_line(len(busy), MAX_LISTED, "project(s)")
    return "\n".join(lines)


def notes_section(context: DigestContext) -> str:
    """
    Part listing the file notes written yesterday

    Args:
        context (DigestContext): digest context
    Returns:
        str: section text
    """
    window = context.window
    with get_db() as db:
        files = [
            str(row.file)
            for row in db.query(Note)
            .filter(Note.date >= window.start - ONE_DAY, Note.date < window.start)
            .order_by(Note.date.desc())
            .all()
        ]
    if not files:
        return "📝 Notes — none written yesterday"
    lines = [f"📝 Notes — {len(files)} written yesterday"]
    lines += [
        f"{BULLET}{shorten(PurePosixPath(file).name, MAX_TITLE_CHARS)}"
        for file in files[:MAX_LISTED]
    ]
    lines += more_line(len(files), MAX_LISTED, "note(s)")
    return "\n".join(lines)
