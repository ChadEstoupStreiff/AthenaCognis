"""Work board data source: tasks completed, due, started, added, edited or moved."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from controllers.activity.base import (
    SUMMARY_CONTENT,
    Activity,
    ContentField,
    DataSource,
    SourceDescriptor,
    TimeRange,
)
from controllers.activity.common import (
    column_values,
    excerpt,
    session_scope,
    tag_names,
    typed_column,
)
from controllers.activity.config import ConfigField, SourceConfig, options_of
from db import (
    KanbanBoard,
    KanbanColumn,
    KanbanColumnTask,
    Project,
    Task,
    TaskHistory,
    TaskProject,
    TaskTag,
)

WORK_DESCRIPTOR = SourceDescriptor(
    "work",
    "Work board",
    "pi pi-th-large",
    "Tasks completed, due, started, added, modified or moved.",
    "athenacognis",
)
# Event kind → Task column holding its single moment.
EVENT_COLUMNS = {
    "completed": typed_column(Task.completed, datetime),
    "due": typed_column(Task.end_date, datetime),
    "started": typed_column(Task.start_date, datetime),
    "added": typed_column(Task.created_at, datetime),
}
# Event kinds read from TaskHistory: every occurrence is an activity.
HISTORY_KINDS = ("modified", "moved")
EVENT_TITLES = {
    "completed": "Completed",
    "due": "Due",
    "started": "Started",
    "added": "Added",
    "modified": "Modified",
    "moved": "Moved",
}
EVENT_OPTIONS = options_of(list(EVENT_TITLES.items()))
DEFAULT_EVENTS = ("completed", "due")

WORK_CONTENT = [
    ContentField(SUMMARY_CONTENT, "Task description"),
    ContentField("event", "Event"),
    ContentField("priority", "Priority"),
    ContentField("column", "Board column", default=False),
    ContentField("change", "Changes (modified / moved)"),
    ContentField("projects", "Projects"),
    ContentField("tags", "Tags"),
    ContentField("done", "Done (due tasks)"),
]


@dataclass(frozen=True)
class TaskRow:
    """Fields of a task used by the feed."""

    id: str
    title: str
    description: str
    priority: float
    moments: dict[str, datetime | None]


@dataclass(frozen=True)
class TaskEvent:
    """One event of a task: a single moment or one history occurrence."""

    kind: str
    moment: datetime
    # "" for single-moment events, else the history row id (keeps ids unique).
    key: str = ""
    detail: str = ""


def history_events(
    session: Session, window: TimeRange, events: Sequence[str]
) -> dict[str, list[TaskEvent]]:
    """
    Load every picked edit and move inside the window

    Args:
        session (Session): session
        window (TimeRange): time window
        events (Sequence[str]): picked event kinds
    Returns:
        dict[str, list[TaskEvent]]: events per task id
    """
    kinds = [kind for kind in events if kind in HISTORY_KINDS]
    if not kinds:
        return {}
    moment = typed_column(TaskHistory.occurred_at, datetime)
    statement = select(
        typed_column(TaskHistory.id, str),
        TaskHistory.task_id,
        typed_column(TaskHistory.kind, str),
        moment,
        typed_column(TaskHistory.detail, str),
    ).where(
        typed_column(TaskHistory.kind, str).in_(kinds),
        moment >= window.start,
        moment < window.end,
    )
    grouped: dict[str, list[TaskEvent]] = {}
    for row_id, task_id, kind, occurred_at, detail in session.execute(statement):
        grouped.setdefault(str(task_id), []).append(
            TaskEvent(str(kind), occurred_at, str(row_id), str(detail or ""))
        )
    return grouped


def task_rows(
    session: Session,
    window: TimeRange,
    events: Sequence[str],
    task_ids: Sequence[str],
) -> list[TaskRow]:
    """
    Load tasks with a picked single-moment event inside the window, or listed

    Args:
        session (Session): session
        window (TimeRange): time window
        events (Sequence[str]): picked event kinds
        task_ids (Sequence[str]): tasks to load anyway (history events)
    Returns:
        list[TaskRow]: tasks
    """
    inside: list[ColumnElement[bool]] = [
        and_(EVENT_COLUMNS[kind] >= window.start, EVENT_COLUMNS[kind] < window.end)
        for kind in events
        if kind in EVENT_COLUMNS
    ]
    if task_ids:
        inside.append(typed_column(Task.id, str).in_(task_ids))
    if not inside:
        return []
    statement = select(
        typed_column(Task.id, str),
        typed_column(Task.title, str),
        typed_column(Task.description, str),
        typed_column(Task.priority, float),
        *EVENT_COLUMNS.values(),
    ).where(or_(*inside))
    rows: list[TaskRow] = []
    for task_id, title, description, priority, *moments in session.execute(statement):
        rows.append(
            TaskRow(
                str(task_id),
                str(title),
                str(description or ""),
                float(priority or 0),
                dict(zip(EVENT_COLUMNS, moments, strict=True)),
            )
        )
    return rows


@dataclass
class TaskContext:
    """Board placement, projects and tags of one task."""

    boards: set[str] = field(default_factory=set)
    columns: set[str] = field(default_factory=set)
    projects: set[str] = field(default_factory=set)
    tags: set[str] = field(default_factory=set)


def contexts_of(session: Session, task_ids: Sequence[str]) -> dict[str, TaskContext]:
    """
    Load board columns, projects and tags of tasks

    Args:
        session (Session): session
        task_ids (Sequence[str]): task ids
    Returns:
        dict[str, TaskContext]: context per task id
    """
    contexts = {task_id: TaskContext() for task_id in task_ids}
    placements = session.execute(
        select(KanbanColumnTask.task_id, KanbanColumn.name, KanbanColumn.board_id)
        .join(KanbanColumn, KanbanColumn.id == KanbanColumnTask.column_id)
        .where(KanbanColumnTask.task_id.in_(task_ids))
    )
    for task_id, column, board in placements:
        contexts[task_id].columns.add(column)
        contexts[task_id].boards.add(board)
    for task_id, project in session.execute(
        select(TaskProject.task_id, TaskProject.project_name).where(
            TaskProject.task_id.in_(task_ids)
        )
    ):
        contexts[task_id].projects.add(project)
    for task_id, tag in session.execute(
        select(TaskTag.task_id, TaskTag.tag).where(TaskTag.task_id.in_(task_ids))
    ):
        contexts[task_id].tags.add(tag)
    return contexts


def matches(context: TaskContext, config: SourceConfig) -> bool:
    """
    Apply the board, project and tag filters (empty filter = any)

    Args:
        context (TaskContext): task context
        config (SourceConfig): work settings
    Returns:
        bool: True when the task passes every filter
    """
    filters = (
        ("boards", context.boards),
        ("projects", context.projects),
        ("tags", context.tags),
    )
    for name, values in filters:
        picked = set(config.choices(name))
        if picked and not picked & values:
            return False
    return True


def moment_events(
    task: TaskRow, events: Sequence[str], window: TimeRange
) -> list[TaskEvent]:
    """
    List the picked single-moment events of a task inside the window

    Args:
        task (TaskRow): task
        events (Sequence[str]): picked event kinds
        window (TimeRange): time window
    Returns:
        list[TaskEvent]: events
    """
    return [
        TaskEvent(kind, moment)
        for kind in events
        if kind in EVENT_COLUMNS
        and (moment := task.moments[kind]) is not None
        and window.contains(moment)
    ]


def task_activity(task: TaskRow, event: TaskEvent, context: TaskContext) -> Activity:
    """
    Build the activity of one task event

    Args:
        task (TaskRow): task
        event (TaskEvent): what happened and when
        context (TaskContext): board, projects, tags
    Returns:
        Activity: normalized activity
    """
    kind = event.kind
    details = {"event": EVENT_TITLES[kind], "priority": f"{task.priority:g}"}
    if event.detail:
        details["change"] = event.detail
    for name, values in (
        ("column", context.columns),
        ("projects", context.projects),
        ("tags", context.tags),
    ):
        if values:
            details[name] = ", ".join(sorted(values))
    if kind == "due":
        details["done"] = "yes" if task.moments["completed"] is not None else "no"
    suffix = f":{event.key}" if event.key else ""
    return Activity(
        id=f"work:{kind}:{task.id}{suffix}",
        source=WORK_DESCRIPTOR.key,
        kind=kind,
        occurred_at=event.moment,
        title=task.title,
        summary=excerpt(task.description),
        link="/work",
        details=details,
    )


class WorkDataSource(DataSource):
    """Tasks of the work board, filtered by event, board, project and tag."""

    descriptor = WORK_DESCRIPTOR

    def is_configured(self) -> bool:
        """
        Work board is built in

        Returns:
            bool: always True
        """
        return True

    def detail(self) -> str:
        """
        Count the open tasks

        Returns:
            str: e.g. "8 open tasks"
        """
        with session_scope() as session:
            count = len(
                session.execute(select(Task.id).where(Task.completed.is_(None))).all()
            )
        return f"{count} open task{'s' if count != 1 else ''}"

    def content_fields(self) -> list[ContentField]:
        """
        Content a task activity can carry

        Returns:
            list[ContentField]: content fields
        """
        return WORK_CONTENT

    def config_fields(self) -> list[ConfigField]:
        """
        Declare events, boards, projects and tags

        Returns:
            list[ConfigField]: fields
        """
        with session_scope() as session:
            boards = [
                (str(board_id), str(name))
                for board_id, name in session.execute(
                    select(
                        typed_column(KanbanBoard.id, str),
                        typed_column(KanbanBoard.name, str),
                    ).order_by(KanbanBoard.name)
                )
            ]
            projects = [(name, name) for name in column_values(session, Project.name)]
            tags = [(name, name) for name in tag_names(session)]
        return [
            ConfigField(
                "events",
                "Events",
                "Which task events join the feed.",
                "multiselect",
                DEFAULT_EVENTS,
                EVENT_OPTIONS,
                "No event",
            ),
            ConfigField(
                "boards",
                "Only from board",
                "None picked: every board, and tasks on none.",
                "multiselect",
                (),
                options_of(boards),
                "All boards",
            ),
            ConfigField(
                "projects",
                "Only from project",
                "None picked: every project.",
                "multiselect",
                (),
                options_of(projects),
                "All projects",
            ),
            ConfigField(
                "tags",
                "Only tasks tagged",
                "None picked: tagged or not.",
                "multiselect",
                (),
                options_of(tags),
                "Any tag",
            ),
        ]

    def collect(self, window: TimeRange) -> list[Activity]:
        """
        Read the task events of the window

        Args:
            window (TimeRange): time window
        Returns:
            list[Activity]: one activity per task event (every edit and move)
        """
        config = self.config()
        events = config.choices("events")
        if not events:
            return []
        with session_scope() as session:
            history = history_events(session, window, events)
            tasks = task_rows(session, window, events, sorted(history))
            contexts = contexts_of(session, [task.id for task in tasks])
        return [
            task_activity(task, event, contexts[task.id])
            for task in tasks
            if matches(contexts[task.id], config)
            for event in moment_events(task, events, window) + history.get(task.id, [])
        ]
