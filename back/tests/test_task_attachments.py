"""Items attached to tasks: tasks API, board, assistant create_task and task rendering."""

import asyncio
from datetime import datetime
from pathlib import Path

import pytest
from conftest import SessionFactory

import views.tasks
from controllers.assistant import context_items, read_tools, write_tools
from controllers.assistant.registry import ToolArgs, ToolError
from db.models import (
    CalendarRecord,
    Contact,
    KanbanBoard,
    KanbanColumn,
    KanbanColumnTask,
    MailMessage,
    Project,
    Task,
    TaskAttachment,
    TaskCalendar,
    TaskContact,
    TaskFile,
    TaskProject,
)

PROJECT = "Alpha"


@pytest.fixture
def world(session_factory: SessionFactory, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """
    Fill the test database: a project, a board, a task, a contact, a time entry and a library file

    Args:
        session_factory (SessionFactory): test database
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
        tmp_path (Path): library root
    Returns:
        Path: library root
    """
    for module in (read_tools, write_tools, context_items, views.tasks):
        monkeypatch.setattr(module, "get_db", session_factory)
    monkeypatch.setattr(read_tools, "SHARED_ROOT", tmp_path)
    (tmp_path / "2026-01-02").mkdir()
    (tmp_path / "2026-01-02" / "spec.txt").write_text("spec")
    with session_factory() as db:
        board = KanbanBoard(id="b1", name="Main")
        db.add_all(
            [
                Project(name=PROJECT, color="#000"),
                board,
                KanbanColumn(id="c1", board_id="b1", name="To do", color="#1", position=0),
                Task(id="other", title="Older task", priority=0),
                Contact(id="ana", name="Ana", notes=""),
                CalendarRecord(id="cal1", project=PROJECT, date=datetime(2026, 3, 2), time_spent=1.0, title="Review"),
            ]
        )
        db.commit()
    return tmp_path


def upsert(**fields: object) -> views.tasks.TaskCreateRequest:
    """
    Build a task request body

    Args:
        **fields (object): fields of the body
    Returns:
        views.tasks.TaskCreateRequest: body
    """
    return views.tasks.TaskCreateRequest(**{"title": "Fix", **fields})


def test_api_stores_and_returns_attachments(world: Path, session_factory: SessionFactory) -> None:
    """
    Store tasks, mail, meetings and time entries attached to a task, and give them back

    Args:
        world (Path): library root
        session_factory (SessionFactory): test database
    Returns:
        None
    """
    attachments = [
        views.tasks.TaskAttachmentBody(kind="mail", ref="m1", title="Invoice"),
        views.tasks.TaskAttachmentBody(kind="meeting", ref="g1", title="Weekly"),
        views.tasks.TaskAttachmentBody(kind="mail", ref="m1", title="Invoice again"),
        views.tasks.TaskAttachmentBody(kind="calendar", ref="cal1"),
    ]
    created = asyncio.run(views.tasks.create_task(upsert(attachments=attachments, calendars=["ignored"])))
    detail = asyncio.run(views.tasks.get_task(created["id"]))
    assert detail["attachments"] == [
        {"kind": "mail", "ref": "m1", "title": "Invoice"},
        {"kind": "meeting", "ref": "g1", "title": "Weekly"},
        {"kind": "calendar", "ref": "cal1", "title": "2026-03-02 · Review"},
    ]
    assert detail["calendars"] == ["cal1"]


def test_update_without_attachments_keeps_them(world: Path, session_factory: SessionFactory) -> None:
    """
    Keep the attached items when an update does not send them (older clients), replace them when it does

    Args:
        world (Path): library root
        session_factory (SessionFactory): test database
    Returns:
        None
    """
    mail = views.tasks.TaskAttachmentBody(kind="mail", ref="m1", title="Invoice")
    created = asyncio.run(views.tasks.create_task(upsert(attachments=[mail])))
    asyncio.run(views.tasks.update_task(created["id"], upsert(title="Renamed")))
    assert len(asyncio.run(views.tasks.get_task(created["id"]))["attachments"]) == 1
    asyncio.run(views.tasks.update_task(created["id"], upsert(attachments=[])))
    assert asyncio.run(views.tasks.get_task(created["id"]))["attachments"] == []
    asyncio.run(views.tasks.delete_task(created["id"]))
    with session_factory() as db:
        assert db.query(TaskAttachment).count() == 0


def test_board_lists_attachments(world: Path, session_factory: SessionFactory) -> None:
    """
    Give each board task its attached items

    Args:
        world (Path): library root
        session_factory (SessionFactory): test database
    Returns:
        None
    """
    task = views.tasks.TaskAttachmentBody(kind="task", ref="other", title="Older task")
    created = asyncio.run(views.tasks.create_task(upsert(attachments=[task])))
    with session_factory() as db:
        db.add(KanbanColumnTask(column_id="c1", task_id=created["id"]))
        db.commit()
    board = asyncio.run(views.tasks.get_kanban_board("b1"))
    assert board["columns"][0]["tasks"][0]["attachments"] == [{"kind": "task", "ref": "other", "title": "Older task"}]


def test_create_task_tool_joins_every_kind(world: Path, session_factory: SessionFactory) -> None:
    """
    Sort joined items into files, people, projects, time entries and attached items

    Args:
        world (Path): library root
        session_factory (SessionFactory): test database
    Returns:
        None
    """
    with session_factory() as db:
        db.add(
            MailMessage(
                id="m1", account_id="a", folder="INBOX", uid=1, subject="Invoice", sender_email="x@y.z", date=datetime(2026, 3, 1)
            )
        )
        db.commit()
    spec = str(world / "2026-01-02" / "spec.txt")
    created = write_tools.create_task(
        ToolArgs(
            {
                "title": "Pay invoice",
                "attachments": [
                    "mail:m1",
                    f"file:{spec}",
                    "contact:ana",
                    f"project:{PROJECT}",
                    "task:other",
                    "calendar:cal1",
                ],
            }
        )
    )
    with session_factory() as db:
        assert db.query(TaskFile).one().file == spec
        assert db.query(TaskContact).one().contact_id == "ana"
        assert db.query(TaskProject).one().project_name == PROJECT
        assert db.query(TaskCalendar).one().calendar_id == "cal1"
        assert {(row.kind, row.ref, row.title) for row in db.query(TaskAttachment)} == {
            ("mail", "m1", "Invoice"),
            ("task", "other", "Older task"),
        }
    rendered = context_items.render_task(str(created["id"]))
    assert "mail:m1 (Invoice)" in rendered and f"file:{spec}" in rendered and "contact:ana" in rendered


def test_create_task_tool_refuses_unknown_items(world: Path, session_factory: SessionFactory) -> None:
    """
    Refuse a missing item or a malformed one, and create nothing

    Args:
        world (Path): library root
        session_factory (SessionFactory): test database
    Returns:
        None
    """
    for token, message in (("mail:nope", "No mail"), ("calendar:nope", "No time entry"), ("blob:x", "Bad item")):
        with pytest.raises(ToolError, match=message):
            write_tools.create_task(ToolArgs({"title": "X", "attachments": [token]}))
    with session_factory() as db:
        assert db.query(Task).count() == 1
