"""Notes, files and memory tools."""

from pathlib import Path

import pytest
from conftest import SessionFactory

from controllers.assistant import library_tools, memory_tools, note_tools
from controllers.assistant.registry import ToolArgs, ToolError
from controllers.assistant.web_fetch import FetchedPage
from db.models import TagFile


def test_create_and_append_note(assistant_env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Create a dated note with a title heading, refuse a duplicate, append and keep history

    Args:
        assistant_env (Path): library root
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    snapshots: list[Path] = []
    monkeypatch.setattr(note_tools.NoteHistory, "snapshot", lambda self, note, force=False: snapshots.append(note))
    created = note_tools.create_note(ToolArgs({"title": "Meeting: plan/v2", "content": "- point one"}))
    path = Path(str(created["path"]))
    assert path.parent.name == "notes" and path.name == "Meeting- plan-v2.md"
    assert path.read_text() == "# Meeting: plan/v2\n\n- point one\n"
    with pytest.raises(ToolError, match="already exists"):
        note_tools.create_note(ToolArgs({"title": "Meeting: plan/v2", "content": "x"}))
    note_tools.append_note(ToolArgs({"path": str(path), "text": "- point two"}))
    assert path.read_text().endswith("- point one\n\n- point two\n")
    assert snapshots == [path]
    assert note_tools.read_note(ToolArgs({"path": str(path)})).startswith("# Meeting")


def test_read_note_refuses_other_files(assistant_env: Path) -> None:
    """
    Only read Markdown files inside a notes folder of the library

    Args:
        assistant_env (Path): library root
    Returns:
        None
    """
    other = assistant_env / "2026-01-01" / "uploads" / "x.md"
    other.parent.mkdir(parents=True)
    other.write_text("secret")
    for path in (str(other), "/etc/passwd", "../../etc/hosts"):
        with pytest.raises(ToolError):
            note_tools.read_note(ToolArgs({"path": path}))


def test_save_web_page_as_markdown(assistant_env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Store a page as Markdown with its source, register it like an upload, refuse overwriting

    Args:
        assistant_env (Path): library root
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    html = b"<html><head><title>Pi facts</title></head><body><p>Pi is 3.14.</p></body></html>"
    monkeypatch.setattr(library_tools, "fetch", lambda url: FetchedPage(url, "text/html", "utf-8", html))
    registered: list[Path] = []
    monkeypatch.setattr(library_tools, "register_new_file", registered.append)
    saved = library_tools.save_web_page_to_library(ToolArgs({"url": "https://example.org/pi"}))
    path = Path(str(saved["path"]))
    assert path.name == "Pi facts.md" and path.parent.name == "web"
    assert path.read_text() == "# Pi facts\n\nSource: https://example.org/pi\n\nPi is 3.14.\n"
    assert registered == [path]
    with pytest.raises(ToolError, match="already exists"):
        library_tools.save_web_page_to_library(ToolArgs({"url": "https://example.org/pi"}))


def test_download_file_keeps_bytes(assistant_env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Store a file unchanged under its announced name in downloads, register it, refuse pages and overwriting

    Args:
        assistant_env (Path): library root
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    body = b"PK\x03\x04 zip bytes"
    seen: list[tuple[str, int | None]] = []

    def fake_fetch(url: str, max_bytes: int | None = None) -> FetchedPage:
        seen.append((url, max_bytes))
        if url.endswith("/page"):
            return FetchedPage(url, "text/html", "utf-8", b"<html></html>")
        return FetchedPage(url, "application/zip", "utf-8", body, filename="Report 2026.zip")

    monkeypatch.setattr(library_tools, "fetch", fake_fetch)
    registered: list[Path] = []
    monkeypatch.setattr(library_tools, "register_new_file", registered.append)
    saved = library_tools.download_file(ToolArgs({"url": "https://example.org/get?id=1"}))
    path = Path(str(saved["path"]))
    assert path.name == "Report 2026.zip" and path.parent.name == "downloads"
    assert path.read_bytes() == body and registered == [path]
    assert seen[0][1] == library_tools.MAX_DOWNLOAD_BYTES
    renamed = library_tools.download_file(
        ToolArgs({"url": "https://example.org/get?id=1", "name": "Q1.zip", "folder": "reports"})
    )
    assert Path(str(renamed["path"])).relative_to(path.parent.parent).as_posix() == "reports/Q1.zip"
    with pytest.raises(ToolError, match="already exists"):
        library_tools.download_file(ToolArgs({"url": "https://example.org/get?id=1"}))
    with pytest.raises(ToolError, match="save_web_page_to_library"):
        library_tools.download_file(ToolArgs({"url": "https://example.org/page"}))


def test_download_name_falls_back_to_url_and_type() -> None:
    """
    Name a download from the URL path, else from its host and content type
    """
    from_url = FetchedPage("https://example.org/files/paper.PDF", "application/pdf", "utf-8", b"")
    assert library_tools.download_name(from_url, None) == "paper.pdf"
    from_type = FetchedPage("https://example.org/", "image/png", "utf-8", b"")
    assert library_tools.download_name(from_type, None) == "example.org.png"


def test_extract_media_text_starts_missing_jobs(assistant_env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Queue OCR when an image has no result, return the text once it exists, refuse documents

    Args:
        assistant_env (Path): library root
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    image = assistant_env / "2026-01-01" / "scan.png"
    image.parent.mkdir(parents=True)
    image.write_bytes(b"png")
    queued: list[str] = []
    monkeypatch.setattr(library_tools.OCRManager, "get", classmethod(lambda cls, file: None))
    monkeypatch.setattr(library_tools.OCRManager, "add_file_to_queue", classmethod(lambda cls, file: queued.append(file)))
    assert "OCR started" in library_tools.extract_media_text(ToolArgs({"path": str(image)}))
    assert queued == [str(image)]
    record = {"file": str(image), "date": None, "ocr": "Invoice 42", "blip": "a receipt"}
    monkeypatch.setattr(library_tools.OCRManager, "get", classmethod(lambda cls, file: record))
    assert library_tools.extract_media_text(ToolArgs({"path": str(image)})) == "Caption: a receipt\n\nText:\nInvoice 42"
    document = image.with_name("doc.pdf")
    document.write_bytes(b"%PDF")
    with pytest.raises(ToolError, match="read_file"):
        library_tools.extract_media_text(ToolArgs({"path": str(document)}))


def test_tag_file_adds_and_removes(assistant_env: Path, session_factory: SessionFactory) -> None:
    """
    Create missing tags, add and remove them on a file

    Args:
        assistant_env (Path): library root
        session_factory (SessionFactory): test database
    Returns:
        None
    """
    report = assistant_env / "2026-01-01" / "report.txt"
    report.parent.mkdir(parents=True)
    report.write_text("hello")
    assert library_tools.tag_file(ToolArgs({"path": str(report), "add": ["thesis", "draft"]}))["tags"] == ["draft", "thesis"]
    assert library_tools.tag_file(ToolArgs({"path": str(report), "remove": ["draft"]}))["tags"] == ["thesis"]
    with session_factory() as db:
        assert db.query(TagFile).count() == 1
    with pytest.raises(ToolError, match="at most"):
        library_tools.tag_file(ToolArgs({"path": str(report), "add": ["x" * 30]}))


def test_memory_remember_recall_forget(assistant_env: Path) -> None:
    """
    Remember facts once, find them by text, forget them by id

    Args:
        assistant_env (Path): test environment
    Returns:
        None
    """
    assert memory_tools.recall(ToolArgs({})) == "Nothing remembered yet."
    saved = memory_tools.remember(ToolArgs({"text": "Thesis deadline is March 3"}))
    memory_tools.remember(ToolArgs({"text": "Prefers French replies"}))
    with pytest.raises(ToolError, match="already"):
        memory_tools.remember(ToolArgs({"text": "thesis deadline is march 3"}))
    found = memory_tools.recall(ToolArgs({"query": "deadline"}))
    assert isinstance(found, list) and [item["id"] for item in found] == [saved["id"]]
    memory_tools.forget(ToolArgs({"id": saved["id"]}))
    assert memory_tools.recall(ToolArgs({"query": "deadline"})) == "Nothing remembered about 'deadline'."
    with pytest.raises(ToolError):
        memory_tools.forget(ToolArgs({"id": saved["id"]}))
