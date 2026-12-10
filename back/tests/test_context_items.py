"""Items attached to chat messages: search per kind, rendering, prompt building."""

import json
from datetime import datetime
from pathlib import Path

import pytest
from conftest import SessionFactory
from fastapi import FastAPI
from fastapi.testclient import TestClient

import views.chat
from controllers.assistant import context_items, read_tools
from controllers.assistant.context_items import (
    ATTACHED_HEADER,
    MISSING_ITEM,
    Attachment,
    parse_attachments,
    render_attachment,
    search_items,
)
from controllers.ChatManager import ChatManager
from tools.prompts import get_prompt
from db.models import (
    CalendarRecord,
    ChatMessage,
    ChatSession,
    Contact,
    ContactProject,
    Project,
    Task,
    TaskProject,
)


@pytest.fixture
def data(session_factory: SessionFactory, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """
    A project, a contact, two tasks and two post-its on the test database

    Args:
        session_factory (SessionFactory): test database
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
        tmp_path (Path): temporary folder
    Returns:
        Path: post-it folder
    """
    for module in ("controllers.assistant.read_tools", "controllers.assistant.context_items", "controllers.ChatManager"):
        monkeypatch.setattr(f"{module}.get_db", session_factory)
    notes = tmp_path / "2026-02-03" / "notes"
    notes.mkdir(parents=True)
    (notes / "standup.md").write_text("Budget review with Ada")
    (notes / "ideas.md").write_text("Nothing here")
    monkeypatch.setattr(context_items, "walk_files", lambda: [str(path) for path in notes.iterdir()])
    with session_factory() as db:
        db.add_all(
            [
                Project(name="Alpha", color="#000", description="Grant work", todo='[{"Done": true, "Task": "Draft"}]'),
                Contact(id="c1", name="Ada Lovelace", email="ada@example.org", notes="Prefers mail"),
                Task(id="t1", title="Write budget", end_date=datetime(2026, 3, 1)),
                Task(id="t2", title="Old thing", completed=datetime(2026, 1, 1)),
                CalendarRecord(
                    id="r1", project="Alpha", date=datetime(2026, 2, 3), time_spent=1.5, title="Budget call",
                    location="Room 4",
                ),
                CalendarRecord(id="r2", project="Alpha", date=datetime(2026, 2, 5), time_spent=2, title="Coding"),
            ]
        )
        db.flush()
        db.add_all([TaskProject(task_id="t1", project_name="Alpha"), ContactProject(contact_id="c1", project_name="Alpha")])
        db.commit()
    return notes


def test_search_lists_open_tasks_first_and_filters(data: Path) -> None:
    """
    List open tasks before completed ones; filter by text
    """
    assert [item.ref for item in search_items("task", None)] == ["t1", "t2"]
    assert [item.title for item in search_items("task", "budget")] == ["Write budget"]
    assert search_items("task", "budget")[0].subtitle == "Alpha"


def test_search_notes_by_name_or_content(data: Path) -> None:
    """
    Match post-its on their name or their text
    """
    assert [item.title for item in search_items("note", "ada")] == ["standup"]
    assert {item.title for item in search_items("note", "")} == {"standup", "ideas"}


def test_search_people_and_projects(data: Path) -> None:
    """
    Find people and projects by text
    """
    assert search_items("contact", "lovelace")[0].ref == "c1"
    assert search_items("project", "grant")[0].ref == "Alpha"


def test_render_reads_fresh_details_and_survives_deletion(data: Path) -> None:
    """
    Render tasks, people and projects with their details; deleted items become a notice
    """
    task = render_attachment(Attachment("task", "t1", "Write budget"))
    assert "Id: t1" in task and "Due: 2026-03-01" in task and "Projects: Alpha" in task
    person = render_attachment(Attachment("contact", "c1", "Ada"))
    assert "Id: c1" in person and "Prefers mail" in person
    assert "[x] Draft" in render_attachment(Attachment("project", "Alpha", "Alpha"))
    assert MISSING_ITEM in render_attachment(Attachment("task", "gone", "Gone"))


def test_parse_skips_malformed_items() -> None:
    """
    Keep only well-formed attachments of known kinds
    """
    raw = json.dumps([{"kind": "task", "ref": "t1", "title": "A"}, {"kind": "bogus", "ref": "x"}, {"kind": "mail"}])
    assert parse_attachments(raw) == [Attachment("task", "t1", "A")]
    assert parse_attachments("not json") == []


def test_attachments_reach_the_prompt(data: Path, session_factory: SessionFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Send attached items' details to the model with the message
    """
    monkeypatch.setattr("controllers.ChatManager.get_model_context_tokens", lambda ai_type, model: 100000)
    with session_factory() as db:
        db.add(ChatSession(id="s1", title="t", date=datetime.now()))
        db.add(
            ChatMessage(
                session_id="s1", user="user", content="Status?", date=datetime.now(),
                attachments=json.dumps([{"kind": "task", "ref": "t1", "title": "Write budget"}]),
            )
        )
        db.commit()
    messages, _files, _calendars = ChatManager.build_messages("s1")
    text = " ".join(part["text"] for part in messages[-1]["content"] if part["type"] == "text")
    assert "--- Task ---" in text and "Write budget" in text


def test_search_endpoint_validates_the_kind(data: Path) -> None:
    """
    Serve search results and refuse unknown kinds
    """
    app = FastAPI()
    app.include_router(views.chat.router)
    client = TestClient(app)
    assert client.get("/chat/context/search", params={"kind": "project"}).json()[0]["ref"] == "Alpha"
    assert client.get("/chat/context/search", params={"kind": "bogus"}).status_code == 422
    assert read_tools.contact_rows(None, 5)[0]["name"] == "Ada Lovelace"


def test_render_mail_gives_its_id(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Write the mail id in the block, so the assistant can pass it to tools instead of searching

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    monkeypatch.setattr(context_items, "mail_detail", lambda ref: {"subject": "Invoice", "body": "Pay by Friday."})
    block = render_attachment(Attachment("mail", "m1", "Invoice"))
    assert block == "--- Mail ---\nId: m1\nSubject: Invoice\nBody: Pay by Friday.\n"


def test_chat_prompt_explains_attached_items() -> None:
    """
    Tell the assistant what attached mail, task, person and project blocks are
    """
    system = get_prompt("chat.system")
    assert all(f"--- {kind} ---" in system for kind in ("Mail", "Task", "Person", "Project"))


def test_attachments_are_listed_by_reference_when_the_read_tool_is_on(
    data: Path, session_factory: SessionFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    List the user's attachments as "kind:ref (title)" without their content when the model can read them

    Args:
        data (Path): library root
        session_factory (SessionFactory): test database
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    monkeypatch.setattr("controllers.ChatManager.get_model_context_tokens", lambda ai_type, model: 100000)
    note = next(data.rglob("*.md"))
    with session_factory() as db:
        db.add(ChatSession(id="s1", title="t", date=datetime.now()))
        db.add(
            ChatMessage(
                session_id="s1", user="user", content="Status?", date=datetime.now(),
                files=json.dumps([str(note)]),
                attachments=json.dumps([{"kind": "task", "ref": "t1", "title": "Write budget"}]),
            )
        )
        db.commit()
    messages, _files, _calendars = ChatManager.build_messages("s1", references=True)
    text = " ".join(part["text"] for part in messages[-1]["content"] if part["type"] == "text")
    assert ATTACHED_HEADER in text
    assert "- task:t1 (Write budget)" in text and f"- file:{note} ({note.name})" in text
    assert "--- Task ---" not in text and "--- File:" not in text


def test_search_time_entries_newest_first(data: Path) -> None:
    """
    List time entries newest first; filter on title, description or project
    """
    assert [item.ref for item in search_items("calendar", None)] == ["r2", "r1"]
    found = search_items("calendar", "budget")
    assert [(item.title, item.subtitle, item.date) for item in found] == [("Budget call", "Alpha · 1.5 h", "2026-02-03")]


def test_time_entries_render_and_parse_as_attachments(data: Path) -> None:
    """
    Render an attached time entry and keep it when reading stored attachments
    """
    block = render_attachment(Attachment("calendar", "r1", "Budget call"))
    assert "--- Time entry ---" in block and "Hours: 1.5" in block and "Room 4" in block
    raw = json.dumps([{"kind": "calendar", "ref": "r1", "title": "Budget call"}])
    assert parse_attachments(raw) == [Attachment("calendar", "r1", "Budget call")]
