"""read_item: any item by "kind:ref", files page by page; edit_note and update_mail_draft."""

from pathlib import Path

import pytest
from conftest import SessionFactory

from controllers.assistant import item_tools, note_tools, people_tools, read_tools
from controllers.assistant.item_tools import read_item, reads_outside_content
from controllers.assistant.registry import PAGE_CHARS, ToolArgs, ToolError
from db.models import Task


@pytest.fixture
def library(session_factory: SessionFactory, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """
    A library with one file and one task on the test database

    Args:
        session_factory (SessionFactory): test database
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
        tmp_path (Path): temporary folder
    Returns:
        Path: library root
    """
    for module in ("controllers.assistant.read_tools", "controllers.assistant.context_items"):
        monkeypatch.setattr(f"{module}.get_db", session_factory)
    monkeypatch.setattr(read_tools, "SHARED_ROOT", tmp_path)
    monkeypatch.setattr(note_tools, "SHARED_ROOT", tmp_path)
    (tmp_path / "long.txt").write_text("x")
    with session_factory() as db:
        db.add(Task(id="t1", title="Write"))
        db.commit()
    return tmp_path


def test_read_item_pages_files_and_renders_items(library: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Read files page by page and other items in full; refuse unknown items

    Args:
        library (Path): library root
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    monkeypatch.setattr(item_tools, "read_content", lambda path, **flags: "a" * (PAGE_CHARS + 5))
    first = read_item(ToolArgs({"item": f"file:{library / 'long.txt'}"}))
    assert f"call again with start={PAGE_CHARS}" in first
    rest = read_item(ToolArgs({"item": f"file:{library / 'long.txt'}", "start": PAGE_CHARS}))
    assert rest.endswith("aaaaa") and "call again" not in rest
    assert "Title: Write" in read_item(ToolArgs({"item": "task:t1"}))
    with pytest.raises(ToolError, match="No task"):
        read_item(ToolArgs({"item": "task:gone"}))


def test_only_outside_content_taints() -> None:
    """
    Treat mail, files and post-its as outside content; tasks, people and projects as the user's own
    """
    assert reads_outside_content({"item": "mail:m1"}) and reads_outside_content({"item": "file:/x"})
    assert not reads_outside_content({"item": "task:t1"})


def test_edit_note_replaces_one_exact_passage(library: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Replace a unique passage, keeping history; refuse missing or repeated passages

    Args:
        library (Path): library root
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    snapshots: list[Path] = []
    monkeypatch.setattr(note_tools.NoteHistory, "snapshot", lambda self, path, force=False: snapshots.append(path))
    note = library / "2026-01-01" / "notes" / "plan.md"
    note.parent.mkdir(parents=True)
    note.write_text("# Plan\n\nShip in May. Ship in May.\nOwner: Ada\n")
    with pytest.raises(ToolError, match="found 2 times"):
        note_tools.edit_note(ToolArgs({"path": str(note), "old_text": "Ship in May."}))
    with pytest.raises(ToolError, match="not found"):
        note_tools.edit_note(ToolArgs({"path": str(note), "old_text": "Owner: Bob"}))
    note_tools.edit_note(ToolArgs({"path": str(note), "old_text": "Owner: Ada", "new_text": "Owner: Grace"}))
    assert note.read_text().endswith("Owner: Grace\n") and snapshots == [note]


def test_update_mail_draft_needs_a_change() -> None:
    """
    Refuse an update that changes nothing
    """
    with pytest.raises(ToolError, match="at least one"):
        people_tools.update_mail_draft(ToolArgs({"draft_id": "d1"}))
