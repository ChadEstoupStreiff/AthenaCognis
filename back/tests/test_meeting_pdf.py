import io
from datetime import date
from pathlib import Path

import fitz
import pytest

from controllers.assistant import scratch_tools
from controllers.assistant.meeting_tools import make_meeting_pdf
from controllers.assistant.registry import ToolArgs, ToolError
from controllers.meetings import library, pdf, store
from controllers.meetings.transcript import Segment

REPO_LOGO = Path(__file__).resolve().parents[2] / "assets" / "logo.png"
LINES = [
    Segment(0.0, 30.0, "We must cut travel costs.", "SPEAKER_00"),
    Segment(30.0, 40.0, "Marketing stays the same.", "SPEAKER_01"),
]


@pytest.fixture
def meeting_id(assistant_env: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> str:
    """
    Create a meeting with names, a summary and to-dos

    Args:
        assistant_env (Path): assistant tools on the test database
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
        tmp_path (Path): temporary directory
    Returns:
        str: meeting id
    """
    monkeypatch.setattr(store, "MEETINGS_ROOT", tmp_path / ".meetings")
    monkeypatch.setattr(library, "LIBRARY_ROOT", tmp_path / "library")
    meeting = store.create_upload("Budget.mp3", io.BytesIO(b"x"))
    store.store_result(meeting, LINES, "en", 40.0)
    store.rename_speakers(meeting, {"SPEAKER_00": "Ana", "SPEAKER_01": "Bob"})
    store.rename(meeting, "Budget review")
    store.save_note(meeting, "summary", "{{SPEAKER_00}} cuts **travel**.")
    store.save_note(meeting, "todos", "- [ ] new travel policy")
    return meeting


def text_of(document: bytes) -> str:
    """
    Extract the text of a PDF

    Args:
        document (bytes): PDF
    Returns:
        str: text of every page
    """
    with fitz.open(stream=document, filetype="pdf") as opened:
        return "\n".join(page.get_text() for page in opened)


def test_html_has_chosen_parts_and_colored_names(meeting_id: str) -> None:
    meeting = store.get_meeting(meeting_id)
    body = pdf.meeting_html(meeting, pdf.PdfOptions(notes=("summary",), transcript=True, timestamps=False))
    assert "Budget review" in body
    assert f'<b style="color:{pdf.SPEAKER_COLORS[0]}">Ana</b> cuts <strong>travel</strong>' in body
    assert "To-dos" not in body
    assert "Transcript" in body and "00:00:00" not in body
    assert "75 %" in body


def test_pdf_renders_with_page_numbers(meeting_id: str) -> None:
    name, document = pdf.meeting_pdf(meeting_id, pdf.PdfOptions(notes=("summary", "todos"), transcript=True))
    text = text_of(document)
    assert name == "Budget review.pdf"
    assert "Ana cuts travel" in text
    assert "We must cut travel costs." in text
    assert "Budget review · 1 / 1" in text


def blank_pdf(pages: int) -> bytes:
    """
    Make an empty A4 document

    Args:
        pages (int): page count
    Returns:
        bytes: PDF
    """
    with fitz.open() as document:
        for _ in range(pages):
            document.new_page(width=fitz.paper_rect(pdf.PAPER).width, height=fitz.paper_rect(pdf.PAPER).height)
        return document.tobytes()


def test_credit_and_logo_only_at_bottom_of_last_page(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pdf, "LOGO_PATH", REPO_LOGO)
    finished = pdf.finish_pages(blank_pdf(2), "Budget review")
    with fitz.open(stream=finished, filetype="pdf") as document:
        first, last = document[0], document[1]
        assert pdf.CREDIT_TEXT not in first.get_text() and not first.get_images()
        assert "Budget review · 2 / 2" in last.get_text()
        [credit] = last.search_for(pdf.CREDIT_TEXT)
        assert credit.y0 > last.rect.height - pdf.MARGIN
        [image] = last.get_images()
        [logo] = last.get_image_rects(image[0])
        assert logo.x1 <= credit.x0 and logo.y0 > last.rect.height - pdf.MARGIN


def test_credit_written_without_missing_logo(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(pdf, "LOGO_PATH", tmp_path / "none.png")
    finished = pdf.finish_pages(blank_pdf(1), "Budget review")
    with fitz.open(stream=finished, filetype="pdf") as document:
        assert pdf.CREDIT_TEXT in document[0].get_text() and not document[0].get_images()


def test_save_never_overwrites(meeting_id: str) -> None:
    options = pdf.PdfOptions()
    first = pdf.save_pdf(meeting_id, options, "meetings", date(2026, 3, 2))
    second = pdf.save_pdf(meeting_id, options, "meetings", date(2026, 3, 2))
    assert first.name == "Budget review.pdf"
    assert second.name == "Budget review (2).pdf"
    with pytest.raises(ValueError):
        pdf.save_pdf(meeting_id, options, "../out", date(2026, 3, 2))


def test_tool_writes_temp_pdf_that_library_save_keeps(meeting_id: str, monkeypatch: pytest.MonkeyPatch) -> None:
    registered: list[Path] = []
    monkeypatch.setattr(scratch_tools, "register_new_file", registered.append)
    made = make_meeting_pdf(ToolArgs({"id": meeting_id}))
    path = Path(str(made["path"]))
    assert path.suffix == ".pdf"
    assert "travel" in text_of(path.read_bytes())
    saved = scratch_tools.save_temp_file_to_library(ToolArgs({"path": str(path), "name": "Minutes"}))
    assert str(saved["path"]).endswith("/Minutes.pdf")
    assert len(registered) == 1


def test_tool_refuses_unknown_note_kinds(meeting_id: str) -> None:
    with pytest.raises(ToolError):
        make_meeting_pdf(ToolArgs({"id": meeting_id, "notes": ["poems"]}))
