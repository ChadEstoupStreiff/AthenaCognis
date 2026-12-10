import io
import json
from datetime import date
from pathlib import Path
from typing import List

import pytest
from conftest import SessionFactory
from fastapi import HTTPException

from controllers import MeetingManager as manager_module
from controllers.MeetingManager import MeetingManager
from controllers.meetings import library, store
from controllers.meetings.final_pass import FinalPassConfig, parse_result
from controllers.meetings.transcript import Segment
from db import Project, ProjectFile, Tag, TagFile, Transcription
from views.meetings import parse_range


@pytest.fixture
def roots(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """
    Keep meeting folders and the library in a temporary directory

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
        tmp_path (Path): temporary directory
    Returns:
        Path: library root
    """
    monkeypatch.setattr(store, "MEETINGS_ROOT", tmp_path / ".meetings")
    monkeypatch.setattr(library, "LIBRARY_ROOT", tmp_path)
    return tmp_path


def uploaded_meeting() -> str:
    """
    Create an uploaded meeting with a final transcript

    Returns:
        str: meeting id
    """
    meeting_id = store.create_upload("call.m4a", io.BytesIO(b"audio"))
    store.store_result(meeting_id, [Segment(0.0, 2.0, "Hello team.", "SPEAKER_00")], "en", 2.0)
    store.rename_speakers(meeting_id, {"SPEAKER_00": "Chris"})
    return meeting_id


def test_save_writes_audio_and_markdown_with_relations(
    session_factory: SessionFactory, roots: Path
) -> None:
    with session_factory() as db:
        db.add_all([Project(name="🗣️ Meeting", color="#000"), Tag(name="Weekly", color="#111")])
        db.commit()
    meeting_id = uploaded_meeting()
    hooked: List[str] = []
    request = library.SaveRequest("Team: sync?", date(2026, 12, 10), "meetings", ["🗣️ Meeting", "Gone"], ["Weekly"])
    paths = library.save(meeting_id, request, hooked.append, hooked.append)
    folder = roots / "2026-12-10" / "meetings"
    assert paths == [str(folder / "Team- sync.m4a"), str(folder / "Team- sync.md")]
    assert hooked == paths
    assert (folder / "Team- sync.m4a").read_bytes() == b"audio"
    assert "**Chris** `00:00:00`\nHello team." in (folder / "Team- sync.md").read_text()
    with session_factory() as db:
        assert {row.file for row in db.query(ProjectFile)} == set(paths)
        assert {row.file for row in db.query(TagFile)} == set(paths)
        assert db.get(Transcription, paths[0]) is not None
    assert store.get_view(meeting_id).saved_files == paths


def test_saving_again_overwrites_its_own_files_only(session_factory: SessionFactory, roots: Path) -> None:
    meeting_id = uploaded_meeting()
    folder = roots / "2026-12-10" / "meetings"
    folder.mkdir(parents=True)
    (folder / "Notes.md").write_text("someone else's")
    request = library.SaveRequest("Notes", date(2026, 12, 10), "meetings", [], [])
    first = library.save(meeting_id, request, lambda path: None, lambda path: None)
    assert first[1].endswith("Notes (2).md")
    assert library.save(meeting_id, request, lambda path: None, lambda path: None) == first
    assert (folder / "Notes.md").read_text() == "someone else's"


@pytest.mark.parametrize("folder", ["", "..", "a/../b", ".meetings", " / "])
def test_folder_cannot_leave_the_library(folder: str) -> None:
    with pytest.raises(ValueError):
        library.safe_folder(folder)


def test_nested_folder_is_cleaned() -> None:
    assert library.safe_folder(" work / meetings/ ") == "work/meetings"


def test_save_without_transcript_is_refused(session_factory: SessionFactory, roots: Path) -> None:
    meeting_id = store.create_live()
    request = library.SaveRequest("Empty", date(2026, 12, 10), "meetings", [], [])
    with pytest.raises(ValueError):
        library.save(meeting_id, request, lambda path: None, lambda path: None)


def test_final_pass_output_is_read_from_its_last_line() -> None:
    output = "some library noise\n" + json.dumps(
        {
            "language": "fr",
            "duration": 3.5,
            "segments": [{"start": 0, "end": 1, "text": "Bonjour", "speaker": "SPEAKER_00"}],
            "warnings": ["w"],
        }
    )
    result = parse_result(output)
    assert result.language == "fr" and result.duration == 3.5 and result.warnings == ["w"]
    assert result.segments == [Segment(0.0, 1.0, "Bonjour", "SPEAKER_00")]


@pytest.mark.parametrize("output", ["", "not json", '{"language": "en"}'])
def test_bad_final_pass_output_is_an_error(output: str) -> None:
    with pytest.raises((ValueError, TypeError)):
        parse_result(output)


def test_failed_final_pass_marks_the_meeting_failed(
    session_factory: SessionFactory, roots: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    meeting_id = store.create_upload("call.wav", io.BytesIO(b"x"))

    def fail(audio: Path, config: FinalPassConfig, progress: Path) -> None:
        """
        Fail like a crashed script

        Args:
            audio (Path): audio file
            config (FinalPassConfig): models
            progress (Path): progress file
        Returns:
            None
        Raises:
            RuntimeError: always
        """
        raise RuntimeError("boom")

    monkeypatch.setattr(manager_module, "run_final_pass", fail)
    with session_factory() as db, pytest.raises(RuntimeError):
        MeetingManager.process(meeting_id, db)
    view = store.get_view(meeting_id)
    assert view.status == store.STATUS_FAILED and view.error == "boom"


def test_queue_twice_reports_the_open_task(session_factory: SessionFactory, roots: Path) -> None:
    meeting_id = store.create_upload("call.wav", io.BytesIO(b"x"))
    assert MeetingManager.request_pass(meeting_id)
    assert not MeetingManager.request_pass(meeting_id)
    assert store.get_view(meeting_id).status == store.STATUS_PROCESSING


@pytest.mark.parametrize(
    ("header", "expected"),
    [(None, None), ("bytes=0-", (0, 99)), ("bytes=10-19", (10, 19)), ("bytes=-30", (70, 99)), ("bytes=90-500", (90, 99))],
)
def test_range_header(header: str, expected: tuple[int, int]) -> None:
    assert parse_range(header, 100) == expected


def test_range_outside_the_file_is_refused() -> None:
    with pytest.raises(HTTPException):
        parse_range("bytes=100-", 100)
