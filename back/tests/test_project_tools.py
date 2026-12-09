"""Projects & tasks tools: update_task, list_board, create_project."""

from pathlib import Path

import pytest
from conftest import SessionFactory

from controllers.assistant import project_tools
from controllers.assistant.registry import ToolArgs, ToolError
from db.models import (
    KanbanBoard,
    KanbanColumn,
    KanbanColumnTask,
    Project,
    Task,
    TaskDependency,
    TaskHistory,
    TaskProject,
)


@pytest.fixture
def board(assistant_env: Path, session_factory: SessionFactory) -> dict[str, str]:
    """
    Store a board (To do, Doing), a project and two tasks; "main" depends on "blocker"

    Args:
        assistant_env (Path): test environment
        session_factory (SessionFactory): test database
    Returns:
        dict[str, str]: task ids by role
    """
    with session_factory() as db:
        db.add(Project(name="Alpha", color="#000"))
        main_board = KanbanBoard(name="Main")
        db.add(main_board)
        db.flush()
        todo = KanbanColumn(board_id=main_board.id, name="To do", color="#1", position=1)
        doing = KanbanColumn(board_id=main_board.id, name="Doing", color="#2", position=2)
        main, blocker = Task(title="Write paper", priority=0), Task(title="Run experiments", priority=1)
        db.add_all([todo, doing, main, blocker])
        db.flush()
        db.add_all(
            [
                KanbanColumnTask(column_id=todo.id, task_id=main.id),
                KanbanColumnTask(column_id=doing.id, task_id=blocker.id),
                TaskProject(task_id=main.id, project_name="Alpha"),
                TaskDependency(task_id=main.id, depends_on_task_id=blocker.id),
            ]
        )
        db.commit()
        return {"main": str(main.id), "blocker": str(blocker.id)}


def test_update_task_changes_only_given_fields(board: dict[str, str], session_factory: SessionFactory) -> None:
    """
    Change title, due date and priority, record history, keep the rest

    Args:
        board (dict[str, str]): task ids
        session_factory (SessionFactory): test database
    Returns:
        None
    """
    result = project_tools.update_task(
        ToolArgs({"id": board["main"], "title": "Write the paper", "due_date": "2026-03-01", "priority": 2})
    )
    assert result["changed"] == ["title", "due date", "priority"]
    with session_factory() as db:
        task = db.get(Task, board["main"])
        assert (task.title, task.priority, str(task.end_date)[:10]) == ("Write the paper", 2, "2026-03-01")
        assert db.query(TaskHistory).filter(TaskHistory.kind == "modified").count() == 1
    project_tools.update_task(ToolArgs({"id": board["main"], "due_date": "none"}))
    with session_factory() as db:
        assert db.get(Task, board["main"]).end_date is None


def test_completion_waits_for_dependencies(board: dict[str, str], session_factory: SessionFactory) -> None:
    """
    Refuse completing a task whose dependency is open; allow it once done

    Args:
        board (dict[str, str]): task ids
        session_factory (SessionFactory): test database
    Returns:
        None
    """
    with pytest.raises(ToolError, match="Run experiments"):
        project_tools.update_task(ToolArgs({"id": board["main"], "completed": True}))
    project_tools.update_task(ToolArgs({"id": board["blocker"], "completed": True}))
    project_tools.update_task(ToolArgs({"id": board["main"], "completed": True}))
    with session_factory() as db:
        assert db.get(Task, board["main"]).completed is not None


def test_move_to_column(board: dict[str, str], session_factory: SessionFactory) -> None:
    """
    Move a task by column name (case-insensitive) and refuse unknown columns

    Args:
        board (dict[str, str]): task ids
        session_factory (SessionFactory): test database
    Returns:
        None
    """
    result = project_tools.update_task(ToolArgs({"id": board["main"], "column": "doing"}))
    assert result["changed"] == ["moved To do → Doing"]
    with pytest.raises(ToolError, match="Columns: To do, Doing"):
        project_tools.update_task(ToolArgs({"id": board["main"], "column": "Archive"}))


def test_list_board_by_column(board: dict[str, str]) -> None:
    """
    Show columns in order, with their tasks, filterable by project

    Args:
        board (dict[str, str]): task ids
    Returns:
        None
    """
    view = project_tools.list_board(ToolArgs({}))
    assert [(column["column"], [task["title"] for task in column["tasks"]]) for column in view["columns"]] == [
        ("To do", ["Write paper"]),
        ("Doing", ["Run experiments"]),
    ]
    alpha = project_tools.list_board(ToolArgs({"project": "Alpha"}))
    assert [len(column["tasks"]) for column in alpha["columns"]] == [1, 0]


def test_create_project_refuses_duplicates(board: dict[str, str], session_factory: SessionFactory) -> None:
    """
    Create a project with a normalized color, refuse an existing name

    Args:
        board (dict[str, str]): task ids
        session_factory (SessionFactory): test database
    Returns:
        None
    """
    assert project_tools.create_project(ToolArgs({"name": "Beta", "color": "22c55e"})) == {"name": "Beta", "color": "#22c55e"}
    with session_factory() as db:
        assert db.get(Project, "Beta") is not None
    with pytest.raises(ToolError, match="already exists"):
        project_tools.create_project(ToolArgs({"name": "alpha"}))
