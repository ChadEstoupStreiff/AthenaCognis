"""Assistant tools on the test database."""

from datetime import datetime
from pathlib import Path

import pytest
from conftest import SessionFactory

from controllers.assistant import read_tools, write_tools
from controllers.assistant.catalog import available_tools
from controllers.assistant.config import AssistantConfig
from controllers.assistant.registry import ToolArgs, ToolError, execute
from db.models import (
    CalendarRecord,
    KanbanBoard,
    KanbanColumn,
    KanbanColumnTask,
    Project,
    ProjectFile,
    Task,
    TaskProject,
)

PROJECT = "Alpha"


@pytest.fixture
def library(session_factory: SessionFactory, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """
    Point the tools to the test database and a temporary library holding one file

    Args:
        session_factory (SessionFactory): test database
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
        tmp_path (Path): temporary folder
    Returns:
        Path: library root
    """
    for module in (read_tools, write_tools):
        monkeypatch.setattr(module, "get_db", session_factory)
    monkeypatch.setattr(read_tools, "SHARED_ROOT", tmp_path)
    (tmp_path / "2026-01-02").mkdir()
    (tmp_path / "2026-01-02" / "report.txt").write_text("hello")
    with session_factory() as db:
        db.add(Project(name=PROJECT, color="#000"))
        board = KanbanBoard(name="Main")
        db.add(board)
        db.flush()
        db.add_all(
            [
                KanbanColumn(board_id=board.id, name="Done", color="#1", position=2),
                KanbanColumn(board_id=board.id, name="To do", color="#2", position=1),
            ]
        )
        db.commit()
    return tmp_path


def config(allow_write: bool) -> AssistantConfig:
    """
    Settings with tools on

    Args:
        allow_write (bool): offer write tools
    Returns:
        AssistantConfig: settings
    """
    return AssistantConfig(True, True, allow_write, 0, 0, False)


def test_write_tools_follow_the_setting() -> None:
    """
    Offer write tools only when allowed, and nothing when tools are off
    """
    assert "create_task" in available_tools(config(True))
    assert "create_task" not in available_tools(config(False))
    assert available_tools(AssistantConfig(True, False, True, 0, 0, False)) == {}


def test_create_task_links_projects_and_lands_in_first_column(
    library: Path, session_factory: SessionFactory
) -> None:
    """
    Create the task, link its project, put it in the lowest-position column
    """
    created = write_tools.create_task(
        ToolArgs({"title": "Write intro", "projects": [PROJECT], "due_date": "2026-02-01", "priority": 2})
    )
    assert created["board"] == "Main / To do"
    with session_factory() as db:
        task = db.query(Task).one()
        assert task.end_date == datetime(2026, 2, 1) and task.priority == 2
        assert db.query(TaskProject).one().project_name == PROJECT
        assert db.query(KanbanColumnTask).count() == 1


def test_create_task_rejects_unknown_projects(library: Path, session_factory: SessionFactory) -> None:
    """
    Refuse unknown project names and create nothing
    """
    with pytest.raises(ToolError, match="Unknown project"):
        write_tools.create_task(ToolArgs({"title": "X", "projects": ["Nope"]}))
    with session_factory() as db:
        assert db.query(Task).count() == 0


def test_log_time_creates_an_entry(library: Path, session_factory: SessionFactory) -> None:
    """
    Log hours through the calendar API
    """
    outcome = execute(
        available_tools(config(True)),
        "log_time",
        {"date": "2026-03-04", "hours": "1.5", "title": "Review", "project": PROJECT, "start_time": "09:30"},
    )
    assert outcome.ok, outcome.result
    with session_factory() as db:
        record = db.query(CalendarRecord).one()
        assert record.time_spent == 1.5 and record.start_time.hour == 9


def test_log_time_rejects_bad_hours(library: Path) -> None:
    """
    Refuse zero or more than a day of hours
    """
    with pytest.raises(ToolError, match="hours"):
        write_tools.log_time(ToolArgs({"date": "2026-03-04", "hours": 30, "title": "x", "project": PROJECT}))


def test_link_file_is_idempotent(library: Path, session_factory: SessionFactory) -> None:
    """
    Link once, then report the existing link
    """
    path = str(library / "2026-01-02" / "report.txt")
    args = ToolArgs({"path": path, "project": PROJECT})
    assert write_tools.link_file_to_project(args).startswith("Added")
    assert "already" in write_tools.link_file_to_project(args)
    with session_factory() as db:
        assert db.query(ProjectFile).count() == 1


def test_read_file_stays_inside_the_library(library: Path) -> None:
    """
    Refuse paths that leave the library or do not exist
    """
    with pytest.raises(ToolError):
        read_tools.shared_file("../../etc/passwd")
    with pytest.raises(ToolError):
        read_tools.shared_file("2026-01-02/missing.txt")
    assert read_tools.shared_file("2026-01-02/report.txt").name == "report.txt"


def test_list_tasks_hides_completed_and_sorts_by_due(library: Path, session_factory: SessionFactory) -> None:
    """
    List open tasks, soonest due first, undated last
    """
    with session_factory() as db:
        db.add_all(
            [
                Task(title="Later", end_date=datetime(2026, 5, 1)),
                Task(title="Undated"),
                Task(title="Soon", end_date=datetime(2026, 4, 1)),
                Task(title="Done", completed=datetime(2026, 1, 1)),
            ]
        )
        db.commit()
    titles = [row["title"] for row in read_tools.list_tasks(ToolArgs({}))]
    assert titles == ["Soon", "Later", "Undated"]
    rows: dict[str, object] = {str(row["title"]): row for row in read_tools.list_tasks(ToolArgs({"include_completed": True}))}
    assert "Done" in rows


def test_about_me_reads_the_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Return the About me text, and a clear error when it is empty

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    monkeypatch.setattr(read_tools, "get_setting", lambda key, default=None: "  PhD student in robotics.  ")
    assert read_tools.about_me(ToolArgs({})) == "PhD student in robotics."
    monkeypatch.setattr(read_tools, "get_setting", lambda key, default=None: "")
    with pytest.raises(ToolError, match="About me"):
        read_tools.about_me(ToolArgs({}))


def test_catalog_names_are_unique_and_writes_are_gated() -> None:
    """
    Keep tool names unique and hide every data-changing tool when changes are off

    Returns:
        None
    """
    from controllers.assistant.catalog import ALL_TOOLS

    names = [tool.name for tool in ALL_TOOLS]
    assert len(names) == len(set(names))
    read_only = available_tools(config(False))
    assert {"update_task", "draft_mail", "create_note", "tag_file"}.isdisjoint(read_only)
    assert {"search_calendar", "get_activity", "search_papers", "recall"} <= set(read_only)
