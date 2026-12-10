"""Items attached to a task: tasks, mail and meetings (TaskAttachment), and time entries (TaskCalendar)."""

from collections import defaultdict
from dataclasses import asdict, dataclass
from typing import Dict, Iterable, List, Literal, Sequence

from sqlalchemy.orm import Session

from db.models import CalendarRecord, TaskAttachment, TaskCalendar

AttachmentKind = Literal["task", "mail", "meeting", "calendar"]
# Kinds kept in TaskAttachment; "calendar" goes to TaskCalendar.
STORED_KINDS = ("task", "mail", "meeting")
CALENDAR_KIND = "calendar"
MAX_TITLE_LENGTH = 512
MAX_REF_LENGTH = 255
DAY_LENGTH = len("YYYY-MM-DD")


@dataclass(frozen=True)
class TaskLink:
    """One attached item, as the API and the assistant show it."""

    kind: str
    ref: str
    title: str


def calendar_title(record: CalendarRecord) -> str:
    """
    Name a time entry: its day and title

    Args:
        record (CalendarRecord): time entry
    Returns:
        str: "YYYY-MM-DD · title"
    """
    return f"{str(record.date)[:DAY_LENGTH]} · {record.title}"


def attachments_of(db: Session, task_ids: Sequence[str]) -> Dict[str, List[Dict[str, str]]]:
    """
    List the items attached to some tasks: tasks, mail, meetings, then time entries

    Args:
        db (Session): session
        task_ids (Sequence[str]): task ids
    Returns:
        Dict[str, List[Dict[str, str]]]: {kind, ref, title} per task id (every id present)
    """
    found: Dict[str, List[Dict[str, str]]] = defaultdict(list)
    if not task_ids:
        return {}
    for row in db.query(TaskAttachment).filter(TaskAttachment.task_id.in_(task_ids)).order_by(TaskAttachment.kind):
        found[str(row.task_id)].append(asdict(TaskLink(str(row.kind), str(row.ref), str(row.title))))
    calendars = (
        db.query(TaskCalendar.task_id, CalendarRecord)
        .join(CalendarRecord, CalendarRecord.id == TaskCalendar.calendar_id)
        .filter(TaskCalendar.task_id.in_(task_ids))
        .order_by(CalendarRecord.date)
    )
    for task_id, record in calendars:
        found[str(task_id)].append(asdict(TaskLink(CALENDAR_KIND, str(record.id), calendar_title(record))))
    return {task_id: found.get(task_id, []) for task_id in task_ids}


def unique_links(links: Iterable[TaskLink]) -> List[TaskLink]:
    """
    Drop repeated and malformed links, keeping the first of each kind and ref

    Args:
        links (Iterable[TaskLink]): attached items
    Returns:
        List[TaskLink]: valid links, in order
    Raises:
        ValueError: when a kind is unknown
    """
    kept: Dict[tuple[str, str], TaskLink] = {}
    for link in links:
        if link.kind not in (*STORED_KINDS, CALENDAR_KIND):
            raise ValueError(f"Unknown attachment kind '{link.kind}'.")
        ref = link.ref.strip()[:MAX_REF_LENGTH]
        if ref and (link.kind, ref) not in kept:
            kept[(link.kind, ref)] = TaskLink(link.kind, ref, (link.title.strip() or ref)[:MAX_TITLE_LENGTH])
    return list(kept.values())


def replace_attachments(db: Session, task_id: str, links: Iterable[TaskLink]) -> None:
    """
    Replace the tasks, mail, meetings and time entries attached to a task

    Args:
        db (Session): session (not committed)
        task_id (str): task id
        links (Iterable[TaskLink]): new attached items
    Returns:
        None
    Raises:
        ValueError: when a kind is unknown
    """
    kept = unique_links(links)
    db.query(TaskAttachment).filter(TaskAttachment.task_id == task_id).delete()
    db.query(TaskCalendar).filter(TaskCalendar.task_id == task_id).delete()
    db.flush()
    for link in kept:
        if link.kind == CALENDAR_KIND:
            db.add(TaskCalendar(task_id=task_id, calendar_id=link.ref))
        else:
            db.add(TaskAttachment(task_id=task_id, kind=link.kind, ref=link.ref, title=link.title))
