"""Conversation context tools: get_chat_context and edit_chat_context."""

import json
from datetime import datetime
from pathlib import Path

import pytest
from conftest import SessionFactory

from controllers.assistant import read_tools
from controllers.assistant.chat_context import ChatContext
from controllers.assistant.registry import ToolArgs, ToolError
from db.models import ChatMessage, ChatSession, Project, Task

AGENT_FILE = "agent.txt"


@pytest.fixture
def library(session_factory: SessionFactory, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """
    A library with two files, a task and a project on the test database

    Args:
        session_factory (SessionFactory): test database
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
        tmp_path (Path): temporary folder
    Returns:
        Path: library root
    """
    for module in (
        "controllers.assistant.read_tools",
        "controllers.assistant.context_items",
        "controllers.assistant.chat_context",
    ):
        monkeypatch.setattr(f"{module}.get_db", session_factory)
    monkeypatch.setattr(read_tools, "SHARED_ROOT", tmp_path)
    for name in ("user.txt", AGENT_FILE):
        (tmp_path / name).write_text(name)
    with session_factory() as db:
        db.add_all([Project(name="Alpha", color="#000"), Task(id="t1", title="Write")])
        db.commit()
    return tmp_path


def history(root: Path) -> list[dict[str, object]]:
    """
    A user message with a file, then an answer that added a file and a task

    Args:
        root (Path): library root
    Returns:
        list[dict[str, object]]: stored messages
    """
    return [
        {"id": "m1", "user": "user", "files": json.dumps([str(root / "user.txt")]), "attachments": None},
        {
            "id": "m2",
            "user": "Claude - x",
            "files": json.dumps([{"path": str(root / AGENT_FILE), "source": "agent"}]),
            "attachments": json.dumps([{"kind": "task", "ref": "t1", "title": "Write"}]),
        },
    ]


def test_context_lists_user_and_assistant_items(library: Path) -> None:
    """
    Report what the user attached and what the assistant added earlier
    """
    context = ChatContext("s1", history(library))
    items = {(entry.kind, entry.added_by) for entry in context.entries()}
    assert items == {("file", "user"), ("file", "assistant"), ("task", "assistant")}


def test_edit_adds_checks_and_refuses_user_items(library: Path) -> None:
    """
    Add existing items, refuse unknown ones and the user's own attachments
    """
    context = ChatContext("s1", history(library))
    _get, edit = context.tools()
    report = str(edit.handler(ToolArgs({"add": ["project:Alpha", "task:nope", "bogus"], "remove": [f"file:{library / 'user.txt'}"]})))
    assert "Added project Alpha" in report and "No task 'nope'" in report and "Bad item" in report
    assert "ask the user" in report
    assert context.persisted_attachments() == [{"kind": "project", "ref": "Alpha", "title": "Alpha"}]
    with pytest.raises(ToolError):
        edit.handler(ToolArgs({}))


def test_removing_an_earlier_addition_updates_the_stored_answer(
    library: Path, session_factory: SessionFactory
) -> None:
    """
    Drop an item the assistant added in an earlier answer from that answer
    """
    with session_factory() as db:
        db.add(ChatSession(id="s1", title="t", date=datetime.now()))
        for message in history(library):
            db.add(ChatMessage(session_id="s1", date=datetime.now(), content="x", **message))
        db.commit()
    context = ChatContext("s1", history(library))
    assert "Removed task" in context.remove("task:t1")
    context.apply_removals()
    with session_factory() as db:
        answer = db.get(ChatMessage, "m2")
        assert answer.attachments is None and AGENT_FILE in answer.files

