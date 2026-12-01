"""Chronological timeline of a project or a person: files, tasks, time entries and mail."""

import os
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from controllers.mail.store import contact_filter
from db.models import (
    CalendarContact,
    CalendarProject,
    CalendarRecord,
    ContactFile,
    MailMessage,
    ProjectFile,
    Task,
    TaskContact,
    TaskProject,
)

EventKind = Literal["file", "task_due", "task_done", "time", "mail"]
Owner = Literal["project", "contact"]
MAX_EVENTS = 1000
MAIL_LIMIT = 300
DATED_PATH = re.compile(r"^/shared/(\d{4}-\d{2}-\d{2})/")


@dataclass(frozen=True)
class TimelineEvent:
    """One dated item of a timeline."""

    kind: EventKind
    date: datetime
    title: str
    detail: str | None
    ref: str


def file_date(path: str) -> datetime | None:
    """
    Date of a library file: the day folder it is stored in, else its modification time

    Args:
        path (str): file path
    Returns:
        Optional[datetime]: date, None when unknown
    """
    match = DATED_PATH.match(path)
    if match:
        try:
            return datetime.fromisoformat(match.group(1))
        except ValueError:
            pass
    try:
        return datetime.fromtimestamp(os.path.getmtime(path))
    except OSError:
        return None


def file_events(paths: Iterable[str]) -> list[TimelineEvent]:
    """
    Turn linked files into events

    Args:
        paths (Iterable[str]): file paths
    Returns:
        list[TimelineEvent]: one event per dated file
    """
    events = []
    for path in set(paths):
        date = file_date(path)
        if date is not None:
            events.append(TimelineEvent("file", date, os.path.basename(path), None, path))
    return events


def task_events(tasks: Iterable[Task]) -> list[TimelineEvent]:
    """
    Turn tasks into due and done events

    Args:
        tasks (Iterable[Task]): tasks
    Returns:
        list[TimelineEvent]: due events (end date) and done events (completion)
    """
    events = []
    for task in tasks:
        due: datetime | None = task.end_date  # type: ignore[assignment]
        done: datetime | None = task.completed  # type: ignore[assignment]
        if due is not None:
            events.append(TimelineEvent("task_due", due, str(task.title), None, str(task.id)))
        if done is not None:
            events.append(TimelineEvent("task_done", done, str(task.title), None, str(task.id)))
    return events


def time_events(records: Iterable[CalendarRecord]) -> list[TimelineEvent]:
    """
    Turn time entries into events

    Args:
        records (Iterable[CalendarRecord]): entries
    Returns:
        list[TimelineEvent]: one event per entry, detail = hours
    """
    return [
        TimelineEvent("time", entry_moment(record), str(record.title), f"{record.time_spent:g} h", str(record.id))
        for record in records
    ]


def entry_moment(record: CalendarRecord) -> datetime:
    """
    Moment of a time entry: its day, at its start time when known

    Args:
        record (CalendarRecord): entry
    Returns:
        datetime: moment
    """
    if record.start_time is None:
        return record.date
    return datetime.combine(record.date.date(), record.start_time.time())


def mail_events(messages: Iterable[MailMessage]) -> list[TimelineEvent]:
    """
    Turn mail into events

    Args:
        messages (Iterable[MailMessage]): messages
    Returns:
        list[TimelineEvent]: one event per message, detail = sender
    """
    return [
        TimelineEvent("mail", message.date, message.subject or "(no subject)", message.sender_email, message.id)
        for message in messages
    ]


def project_events(db: Session, name: str) -> list[TimelineEvent]:
    """
    Collect the events of a project

    Args:
        db (Session): session
        name (str): project name
    Returns:
        list[TimelineEvent]: unsorted events
    """
    paths: list[str] = list(db.scalars(select(ProjectFile.file).where(ProjectFile.project == name)))
    tasks = db.query(Task).join(TaskProject, TaskProject.task_id == Task.id).filter(TaskProject.project_name == name)
    records = db.query(CalendarRecord).join(CalendarProject, CalendarProject.calendar_id == CalendarRecord.id)
    records = records.filter(CalendarProject.project == name)
    return file_events(paths) + task_events(tasks.all()) + time_events(records.all())


def contact_events(db: Session, contact_id: str) -> list[TimelineEvent]:
    """
    Collect the events of a person, mail included

    Args:
        db (Session): session
        contact_id (str): contact id
    Returns:
        list[TimelineEvent]: unsorted events
    """
    paths: list[str] = list(db.scalars(select(ContactFile.file).where(ContactFile.contact_id == contact_id)))
    tasks = db.query(Task).join(TaskContact, TaskContact.task_id == Task.id).filter(TaskContact.contact_id == contact_id)
    records = db.query(CalendarRecord).join(CalendarContact, CalendarContact.calendar_id == CalendarRecord.id)
    records = records.filter(CalendarContact.contact_id == contact_id)
    messages = (
        db.query(MailMessage)
        .filter(contact_filter(contact_id), MailMessage.trashed_at.is_(None), MailMessage.is_purged.is_(False))
        .order_by(MailMessage.date.desc())
        .limit(MAIL_LIMIT)
    )
    return file_events(paths) + task_events(tasks.all()) + time_events(records.all()) + mail_events(messages.all())


def build_timeline(db: Session, owner: Owner, key: str) -> list[TimelineEvent]:
    """
    Timeline of a project or person, newest first

    Args:
        db (Session): session
        owner (Owner): "project" or "contact"
        key (str): project name or contact id
    Returns:
        list[TimelineEvent]: at most MAX_EVENTS events, newest first
    """
    events = project_events(db, key) if owner == "project" else contact_events(db, key)
    events.sort(key=lambda event: event.date, reverse=True)
    return events[:MAX_EVENTS]
