"""Items linked to a person besides files, projects and tags: tasks, time entries, meetings."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, List, Optional

from sqlalchemy.orm import Session

from controllers.meetings import store, voice_store
from db.models import (
    CalendarContact,
    CalendarProject,
    CalendarRecord,
    Meeting,
    Task,
    TaskContact,
)

TIME_FORMAT = "%H:%M"


@dataclass(frozen=True)
class LinkedTask:
    """Task a person takes part in."""

    id: str
    title: str
    end_date: Optional[str]
    completed: Optional[str]
    priority: float


@dataclass(frozen=True)
class LinkedRecord:
    """Time entry a person took part in."""

    id: str
    title: str
    date: str
    start_time: Optional[str]
    hours: float
    projects: List[str]


@dataclass(frozen=True)
class LinkedMeeting:
    """Meeting where a person is one of the speakers."""

    id: str
    title: str
    created: str
    status: str
    speakers: List[str]


@dataclass(frozen=True)
class ContactLinks:
    """Everything linked to a person that the contact itself does not list."""

    tasks: List[LinkedTask] = field(default_factory=list)
    records: List[LinkedRecord] = field(default_factory=list)
    meetings: List[LinkedMeeting] = field(default_factory=list)
    # Voice samples learned from meetings (speaker recognition).
    voice_samples: int = 0


def iso(moment: object) -> Optional[str]:
    """
    Format an optional moment (untyped model columns)

    Args:
        moment (object): datetime, or None when unset
    Returns:
        Optional[str]: ISO text, None when unset
    """
    return moment.isoformat() if isinstance(moment, datetime) else None


def linked_tasks(db: Session, contact_id: str) -> List[LinkedTask]:
    """
    List the tasks of a person: open first (by due date), then done (newest first)

    Args:
        db (Session): session
        contact_id (str): contact id
    Returns:
        List[LinkedTask]: tasks
    """
    rows = db.query(Task).join(TaskContact, TaskContact.task_id == Task.id).filter(TaskContact.contact_id == contact_id)
    tasks = [
        LinkedTask(str(task.id), str(task.title), iso(task.end_date), iso(task.completed), float(task.priority or 0))
        for task in rows.all()
    ]
    open_tasks = sorted((task for task in tasks if task.completed is None), key=lambda task: task.end_date or "~")
    done = sorted((task for task in tasks if task.completed is not None), key=lambda task: task.completed or "", reverse=True)
    return open_tasks + done


def linked_records(db: Session, contact_id: str) -> List[LinkedRecord]:
    """
    List the time entries of a person, newest first

    Args:
        db (Session): session
        contact_id (str): contact id
    Returns:
        List[LinkedRecord]: entries
    """
    rows = (
        db.query(CalendarRecord)
        .join(CalendarContact, CalendarContact.calendar_id == CalendarRecord.id)
        .filter(CalendarContact.contact_id == contact_id)
        .order_by(CalendarRecord.date.desc())
        .all()
    )
    projects: Dict[str, List[str]] = {}
    links = db.query(CalendarProject).filter(CalendarProject.calendar_id.in_([record.id for record in rows]))
    for link in links.all():
        projects.setdefault(str(link.calendar_id), []).append(str(link.project))
    return [
        LinkedRecord(
            str(record.id),
            str(record.title),
            record.date.date().isoformat(),
            record.start_time.strftime(TIME_FORMAT) if record.start_time is not None else None,
            float(record.time_spent),
            projects.get(str(record.id), []),
        )
        for record in rows
    ]


def linked_meetings(db: Session, contact_id: str) -> List[LinkedMeeting]:
    """
    List the meetings where a person is linked to a speaker, newest first

    Args:
        db (Session): session
        contact_id (str): contact id
    Returns:
        List[LinkedMeeting]: meetings
    """
    rows = (
        db.query(Meeting)
        .filter(Meeting.speaker_contacts.contains(contact_id))
        .order_by(Meeting.created.desc())
        .all()
    )
    now = datetime.now()
    meetings: List[LinkedMeeting] = []
    for meeting in rows:
        labels = [label for label, linked in store.load_names(meeting.speaker_contacts).items() if linked == contact_id]
        if labels:
            meetings.append(
                LinkedMeeting(meeting.id, meeting.title, meeting.created.isoformat(), store.shown_status(meeting, now), labels)
            )
    return meetings


def contact_links(db: Session, contact_id: str) -> ContactLinks:
    """
    Collect the tasks, time entries, meetings and voice samples of a person

    Args:
        db (Session): session
        contact_id (str): contact id
    Returns:
        ContactLinks: linked items
    """
    return ContactLinks(
        linked_tasks(db, contact_id),
        linked_records(db, contact_id),
        linked_meetings(db, contact_id),
        voice_store.count_prints(db, contact_id),
    )
