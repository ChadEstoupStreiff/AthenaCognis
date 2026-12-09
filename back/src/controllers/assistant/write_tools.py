"""Assistant tools that change data: create tasks, log time, link files to projects."""

import json
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from controllers.assistant.read_tools import shared_file
from controllers.assistant.registry import Tool, ToolArgs, ToolError, ToolParam
from db import get_db
from db.models import (
    KanbanBoard,
    KanbanColumn,
    KanbanColumnTask,
    Project,
    ProjectFile,
    Task,
    TaskProject,
)
from views.calendar import create_calendar_record

LOWEST_PRIORITY = -1
HIGHEST_PRIORITY = 4
DEFAULT_PRIORITY = 0
MAX_HOURS_PER_ENTRY = 24.0
TIME_FORMAT_LENGTH = len("HH:MM")

JsonRow = dict[str, object]


def parse_day(value: str | None, name: str) -> datetime | None:
    """
    Parse an optional ISO day argument

    Args:
        value (Optional[str]): "YYYY-MM-DD" (a time part is accepted)
        name (str): argument name, for the error
    Returns:
        Optional[datetime]: parsed day, None when absent
    Raises:
        ToolError: when malformed
    """
    if value is None:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError as error:
        raise ToolError(f"Argument '{name}' must be a date like 2026-01-31.") from error


def check_projects(db: Session, names: list[str]) -> None:
    """
    Make sure every project exists

    Args:
        db (Session): session
        names (list[str]): project names
    Returns:
        None
    Raises:
        ToolError: naming the unknown projects
    """
    known: set[str] = set(db.scalars(select(Project.name).where(Project.name.in_(names))))
    unknown = [name for name in names if name not in known]
    if unknown:
        raise ToolError(f"Unknown project(s): {', '.join(unknown)}. Use list_projects for exact names.")


def find_board(db: Session, board_name: str | None) -> KanbanBoard | None:
    """
    Pick the board of a new task: the named one, else the first by name

    Args:
        db (Session): session
        board_name (Optional[str]): wanted board (case-insensitive)
    Returns:
        Optional[KanbanBoard]: board, None when there is no board
    Raises:
        ToolError: when the named board does not exist
    """
    boards = db.query(KanbanBoard).order_by(KanbanBoard.name).all()
    if board_name is None:
        return boards[0] if boards else None
    board = next((board for board in boards if str(board.name).lower() == board_name.lower()), None)
    if board is None:
        names = ", ".join(str(board.name) for board in boards) or "none"
        raise ToolError(f"Unknown board '{board_name}'. Boards: {names}.")
    return board


def place_on_board(db: Session, task_id: str, board_name: str | None) -> str | None:
    """
    Put a task in the first column of a board

    Args:
        db (Session): session
        task_id (str): task id
        board_name (Optional[str]): wanted board
    Returns:
        Optional[str]: "board / column", None when no board has a column
    """
    board = find_board(db, board_name)
    if board is None:
        return None
    column = (
        db.query(KanbanColumn).filter(KanbanColumn.board_id == board.id).order_by(KanbanColumn.position).first()
    )
    if column is None:
        return None
    db.add(KanbanColumnTask(column_id=column.id, task_id=task_id))
    return f"{board.name} / {column.name}"


def task_priority(args: ToolArgs) -> int:
    """
    Read and check the priority argument

    Args:
        args (ToolArgs): call arguments
    Returns:
        int: priority (-1 idea … 4 bug)
    Raises:
        ToolError: when out of range
    """
    priority = args.integer("priority", DEFAULT_PRIORITY)
    if not LOWEST_PRIORITY <= priority <= HIGHEST_PRIORITY:
        raise ToolError(f"Priority must be between {LOWEST_PRIORITY} and {HIGHEST_PRIORITY}.")
    return priority


def create_task(args: ToolArgs) -> JsonRow:
    """
    Create a task, linked to projects and placed on a board

    Args:
        args (ToolArgs): title, description, projects, due_date, priority, board
    Returns:
        JsonRow: new task id and placement
    """
    projects = args.strings("projects")
    task = Task(
        title=args.required_text("title"),
        description=args.text("description"),
        end_date=parse_day(args.text("due_date"), "due_date"),
        priority=task_priority(args),
    )
    with get_db() as db:
        check_projects(db, projects)
        db.add(task)
        db.flush()
        for project in projects:
            db.add(TaskProject(task_id=task.id, project_name=project))
        placement = place_on_board(db, str(task.id), args.text("board"))
        db.commit()
        return {"id": task.id, "title": task.title, "board": placement or "not on a board"}


def entry_start(args: ToolArgs) -> str | None:
    """
    Read the optional start time as "HH:MM:SS"

    Args:
        args (ToolArgs): call arguments
    Returns:
        Optional[str]: start time, None when absent
    Raises:
        ToolError: when malformed
    """
    raw = args.text("start_time")
    if raw is None:
        return None
    text = f"{raw}:00" if len(raw) == TIME_FORMAT_LENGTH else raw
    try:
        datetime.strptime(text, "%H:%M:%S")
    except ValueError as error:
        raise ToolError("Argument 'start_time' must look like 14:30.") from error
    return text


def log_time(args: ToolArgs) -> JsonRow:
    """
    Log a time entry on a project

    Args:
        args (ToolArgs): date, hours, title, project, description, start_time
    Returns:
        JsonRow: new entry id
    Raises:
        ToolError: when hours are out of range or the entry is refused
    """
    hours = args.number("hours")
    if hours is None or not 0 < hours <= MAX_HOURS_PER_ENTRY:
        raise ToolError(f"Argument 'hours' must be between 0 and {MAX_HOURS_PER_ENTRY:g}.")
    day = parse_day(args.required_text("date"), "date")
    try:
        created = create_calendar_record(
            date=day.date().isoformat() if day else "",
            time_spent=hours,
            title=args.required_text("title"),
            projects=json.dumps([args.required_text("project")]),
            description=args.text("description"),
            start_time=entry_start(args),
        )
    except HTTPException as error:
        raise ToolError(str(error.detail)) from error
    return {"id": created["id"], "hours": hours}


def link_file_to_project(args: ToolArgs) -> str:
    """
    Add a library file to a project

    Args:
        args (ToolArgs): path, project
    Returns:
        str: what was done
    """
    path = str(shared_file(args.required_text("path")))
    project = args.required_text("project")
    with get_db() as db:
        check_projects(db, [project])
        if db.query(ProjectFile).filter_by(file=path, project=project).first() is not None:
            return f"{path} was already in {project}."
        db.add(ProjectFile(file=path, project=project))
        db.commit()
    return f"Added {path} to {project}."


WRITE_TOOLS = (
    Tool(
        "create_task",
        "Create a task (put on the first column of a board).",
        create_task,
        (
            ToolParam("title", "string", "short title", required=True),
            ToolParam("description", "string", "details, markdown"),
            ToolParam("projects", "string[]", "exact project names"),
            ToolParam("due_date", "string", "due day, YYYY-MM-DD"),
            ToolParam("priority", "integer", "-1 idea, 0 low (default), 1 medium, 2 high, 3 critical, 4 bug"),
            ToolParam("board", "string", "board name (default: first board)"),
        ),
        writes=True,
        group="projects",
    ),
    Tool(
        "log_time",
        "Log hours worked on a project.",
        log_time,
        (
            ToolParam("date", "string", "day, YYYY-MM-DD", required=True),
            ToolParam("hours", "number", "hours spent, e.g. 1.5", required=True),
            ToolParam("title", "string", "what was done", required=True),
            ToolParam("project", "string", "exact project name", required=True),
            ToolParam("description", "string", "details"),
            ToolParam("start_time", "string", "start, HH:MM"),
        ),
        writes=True,
        group="time",
    ),
    Tool(
        "link_file_to_project",
        "Add a library file to a project.",
        link_file_to_project,
        (
            ToolParam("path", "string", "file path from search_files", required=True),
            ToolParam("project", "string", "exact project name", required=True),
        ),
        writes=True,
        group="files",
    ),
)
