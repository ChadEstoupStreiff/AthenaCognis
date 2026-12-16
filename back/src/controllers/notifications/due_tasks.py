"""Report open tasks reaching their end date: `task.due_soon` before, `task.due` at the time."""

from collections.abc import Callable
from datetime import datetime, timedelta

from controllers.notifications import events as ev
from controllers.notifications.links import TASK_ID_FIELD
from db import Task, get_db

DUE_FORMAT = "%Y-%m-%d %H:%M"
SECONDS_PER_MINUTE = 60

Emitter = Callable[[str, dict[str, object]], None]


def _fields_of(task: Task) -> dict[str, object]:
    """
    Event fields of a task

    Args:
        task (Task): task
    Returns:
        dict[str, object]: title, description, due, priority, task id
    """
    due = task.end_date.strftime(DUE_FORMAT) if task.end_date else ""
    return {
        "title": task.title,
        "description": task.description or "",
        "due": due,
        "priority": task.priority,
        TASK_ID_FIELD: task.id,
    }


def open_tasks_ending(start: datetime, end: datetime) -> list[dict[str, object]]:
    """
    Fields of the open tasks whose end date falls in (start, end]

    Args:
        start (datetime): window start, excluded (naive UTC)
        end (datetime): window end, included (naive UTC)
    Returns:
        list[dict[str, object]]: task fields
    """
    with get_db() as db:
        tasks = (
            db.query(Task)
            .filter(
                Task.completed.is_(None), Task.end_date > start, Task.end_date <= end
            )
            .all()
        )
        return [_fields_of(task) for task in tasks]


def report_due(since: datetime, until: datetime, send: Emitter) -> int:
    """
    Emit `task.due` per open task whose end date falls in (since, until]

    Args:
        since (datetime): end of the previous check (excluded)
        until (datetime): this check (included)
        send (Emitter): event emitter
    Returns:
        int: events emitted
    """
    found = open_tasks_ending(since, until)
    for fields in found:
        send(ev.TASK_DUE, fields)
    return len(found)


def report_due_soon(
    since: datetime, until: datetime, lead: timedelta, send: Emitter
) -> int:
    """
    Emit `task.due_soon` per open task whose end date entered the lead window

    Args:
        since (datetime): end of the previous check (excluded)
        until (datetime): this check (included)
        lead (timedelta): warning time before the end date (0 = no warning)
        send (Emitter): event emitter
    Returns:
        int: events emitted
    """
    if lead <= timedelta(0):
        return 0
    found = open_tasks_ending(since + lead, until + lead)
    minutes = int(lead.total_seconds() // SECONDS_PER_MINUTE)
    for fields in found:
        send(ev.TASK_DUE_SOON, {**fields, "minutes": minutes})
    return len(found)
