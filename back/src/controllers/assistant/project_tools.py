"""Projects & tasks tools: change tasks, read boards, create projects."""

from datetime import UTC, datetime

from sqlalchemy.orm import Session

from controllers.assistant.read_tools import task_projects
from controllers.assistant.registry import Tool, ToolArgs, ToolError, ToolParam
from controllers.assistant.write_tools import (
    HIGHEST_PRIORITY,
    LOWEST_PRIORITY,
    find_board,
    parse_day,
)
from db import get_db
from db.models import (
    KanbanColumn,
    KanbanColumnTask,
    Project,
    Task,
    TaskDependency,
    TaskHistory,
)

MAX_HISTORY_DETAIL = 512
MAX_PROJECT_NAME = 50
DEFAULT_PROJECT_COLOR = "#6366f1"
CLEAR_VALUE = "none"
BOARD_TASK_LIMIT = 40

JsonRow = dict[str, object]


def find_task(db: Session, task_id: str) -> Task:
    """
    Load a task by id

    Args:
        db (Session): session
        task_id (str): task id
    Returns:
        Task: task
    Raises:
        ToolError: when unknown
    """
    task = db.get(Task, task_id)
    if task is None:
        raise ToolError(f"No task with id '{task_id}'. Use list_tasks to find ids.")
    return task


def record_history(db: Session, task_id: str, kind: str, detail: str) -> None:
    """
    Add a board history event, like edits made in the app

    Args:
        db (Session): session
        task_id (str): task id
        kind (str): "modified" or "moved"
        detail (str): changed fields or columns
    Returns:
        None
    """
    db.add(TaskHistory(task_id=task_id, kind=kind, occurred_at=datetime.now(UTC).replace(tzinfo=None), detail=detail[:MAX_HISTORY_DETAIL]))


def unmet_dependencies(db: Session, task_id: str) -> list[str]:
    """
    Titles of the open tasks this task depends on

    Args:
        db (Session): session
        task_id (str): task id
    Returns:
        list[str]: titles
    """
    blocking_ids = [row.depends_on_task_id for row in db.query(TaskDependency).filter(TaskDependency.task_id == task_id)]
    if not blocking_ids:
        return []
    blocking = db.query(Task).filter(Task.id.in_(blocking_ids), Task.completed.is_(None)).all()
    return [str(task.title) for task in blocking]


def set_completed(db: Session, task: Task, done: bool) -> None:
    """
    Complete or reopen a task (completion needs its dependencies done)

    Args:
        db (Session): session
        task (Task): task
        done (bool): completed
    Returns:
        None
    Raises:
        ToolError: when dependencies are still open
    """
    if not done:
        task.completed = None  # type: ignore[assignment]
        return
    unmet = unmet_dependencies(db, str(task.id))
    if unmet:
        raise ToolError(f"Cannot complete: these dependencies are still open: {', '.join(unmet)}.")
    if task.completed is None:
        task.completed = datetime.now(UTC).replace(tzinfo=None)


def move_to_column(db: Session, task_id: str, column_name: str) -> str:
    """
    Move a task to another column of its board

    Args:
        db (Session): session
        task_id (str): task id
        column_name (str): target column (case-insensitive)
    Returns:
        str: "from → to"
    Raises:
        ToolError: when the task is on no board or the column does not exist there
    """
    entry = db.query(KanbanColumnTask).filter(KanbanColumnTask.task_id == task_id).first()
    if entry is None:
        raise ToolError("This task is on no board, so it cannot change column.")
    current = db.get(KanbanColumn, entry.column_id)
    columns = db.query(KanbanColumn).filter(KanbanColumn.board_id == current.board_id).all() if current else []
    target = next((column for column in columns if str(column.name).lower() == column_name.lower()), None)
    if target is None:
        names = ", ".join(str(column.name) for column in columns)
        raise ToolError(f"No column '{column_name}' on this board. Columns: {names}.")
    moved = f"{current.name if current else '?'} → {target.name}"
    entry.column_id = target.id
    return moved


def apply_fields(task: Task, args: ToolArgs) -> list[str]:
    """
    Copy the given fields onto a task

    Args:
        task (Task): task
        args (ToolArgs): title, description, due_date ("none" clears), priority
    Returns:
        list[str]: names of the changed fields
    Raises:
        ToolError: when the priority is out of range or the date malformed
    """
    changed: list[str] = []
    for name in ("title", "description"):
        value = args.text(name)
        if value is not None and value != getattr(task, name):
            setattr(task, name, value)
            changed.append(name)
    due = args.text("due_date")
    if due is not None:
        task.end_date = None if due.lower() == CLEAR_VALUE else parse_day(due, "due_date")  # type: ignore[assignment]
        changed.append("due date")
    priority = args.number("priority")
    if priority is not None:
        if not LOWEST_PRIORITY <= priority <= HIGHEST_PRIORITY:
            raise ToolError(f"Priority must be between {LOWEST_PRIORITY} and {HIGHEST_PRIORITY}.")
        task.priority = priority  # type: ignore[assignment]
        changed.append("priority")
    return changed


def update_task(args: ToolArgs) -> JsonRow:
    """
    Change a task: fields, completion and board column

    Args:
        args (ToolArgs): id, title, description, due_date, priority, completed, column
    Returns:
        JsonRow: task id, title, what changed
    """
    task_id = args.required_text("id")
    with get_db() as db:
        task = find_task(db, task_id)
        changed = apply_fields(task, args)
        if args.has("completed"):
            set_completed(db, task, args.flag("completed"))
            changed.append("completed" if task.completed else "reopened")
        if changed:
            record_history(db, task_id, "modified", ", ".join(changed))
        column = args.text("column")
        if column is not None:
            moved = move_to_column(db, task_id, column)
            record_history(db, task_id, "moved", moved)
            changed.append(f"moved {moved}")
        db.commit()
        return {"id": task_id, "title": task.title, "changed": changed or ["nothing"]}


def column_tasks(db: Session, column: KanbanColumn, project: str | None) -> list[JsonRow]:
    """
    Tasks of one board column, open first

    Args:
        db (Session): session
        column (KanbanColumn): column
        project (Optional[str]): keep only tasks of this project
    Returns:
        list[JsonRow]: tasks with due day, priority and projects
    """
    tasks = db.query(Task).join(KanbanColumnTask, KanbanColumnTask.task_id == Task.id).filter(KanbanColumnTask.column_id == column.id).all()
    projects = task_projects([str(task.id) for task in tasks])
    rows = [
        {"id": task.id, "title": task.title, "due": task.end_date, "priority": task.priority,
         "done": task.completed is not None, "projects": projects.get(str(task.id), [])}
        for task in tasks
    ]
    if project:
        rows = [row for row in rows if project in row["projects"]]  # type: ignore[operator]
    rows.sort(key=lambda row: (bool(row["done"]), row["due"] is None, str(row["due"] or "")))
    return rows[:BOARD_TASK_LIMIT]


def list_board(args: ToolArgs) -> JsonRow:
    """
    Show a board column by column

    Args:
        args (ToolArgs): board, project
    Returns:
        JsonRow: board name and its columns with their tasks
    Raises:
        ToolError: when there is no board
    """
    project = args.text("project")
    with get_db() as db:
        board = find_board(db, args.text("board"))
        if board is None:
            raise ToolError("There is no board yet.")
        columns = db.query(KanbanColumn).filter(KanbanColumn.board_id == board.id).order_by(KanbanColumn.position).all()
        return {
            "board": board.name,
            "columns": [{"column": column.name, "tasks": column_tasks(db, column, project)} for column in columns],
        }


def create_project(args: ToolArgs) -> JsonRow:
    """
    Create a project

    Args:
        args (ToolArgs): name, description, color
    Returns:
        JsonRow: new project
    Raises:
        ToolError: when the name is too long or taken
    """
    name = args.required_text("name")
    if len(name) > MAX_PROJECT_NAME:
        raise ToolError(f"Project names have at most {MAX_PROJECT_NAME} characters.")
    color = args.text("color", DEFAULT_PROJECT_COLOR) or DEFAULT_PROJECT_COLOR
    color = color if color.startswith("#") else f"#{color}"
    with get_db() as db:
        if db.query(Project).filter(Project.name.ilike(name)).first() is not None:
            raise ToolError(f"A project named '{name}' already exists.")
        db.add(Project(name=name, description=args.text("description"), color=color, notes="", todo="[]"))
        db.commit()
    return {"name": name, "color": color}


PROJECT_TOOLS = (
    Tool(
        "update_task",
        "Change a task: title, description, due date, priority, completion or board column. "
        "Only the given fields change.",
        update_task,
        (
            ToolParam("id", "string", "task id from list_tasks or list_board", required=True),
            ToolParam("title", "string", "new title"),
            ToolParam("description", "string", "new description, markdown"),
            ToolParam("due_date", "string", 'new due day, YYYY-MM-DD, or "none" to clear it'),
            ToolParam("priority", "integer", "-1 idea, 0 low, 1 medium, 2 high, 3 critical, 4 bug"),
            ToolParam("completed", "boolean", "true marks it done, false reopens it"),
            ToolParam("column", "string", "board column to move it to, e.g. In progress"),
        ),
        writes=True,
        group="projects",
    ),
    Tool(
        "list_board",
        "Show a Kanban board column by column with its tasks (what is in progress, blocked, done).",
        list_board,
        (
            ToolParam("board", "string", "board name (default: first board)"),
            ToolParam("project", "string", "only tasks of this project"),
        ),
        group="projects",
    ),
    Tool(
        "create_project",
        "Create a project.",
        create_project,
        (
            ToolParam("name", "string", f"project name, at most {MAX_PROJECT_NAME} characters", required=True),
            ToolParam("description", "string", "what the project is about"),
            ToolParam("color", "string", "hex color, e.g. #22c55e"),
        ),
        writes=True,
        group="projects",
    ),
)
