from datetime import date, datetime
from pathlib import Path

import pytest
from conftest import SessionFactory
from sqlalchemy import event

from controllers import MeetingManager as manager_module
from controllers.MeetingManager import MeetingManager
from controllers.meetings import library, store, tagged
from controllers.meetings.final_pass import FinalResult
from controllers.meetings.transcript import Segment
from db import Tag, TagFile, Transcription

TAG = "Meeting"


@pytest.fixture
def library_root(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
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


def library_file(root: Path, name: str, tag: str, session_factory: SessionFactory) -> str:
    """
    Create a library file carrying a tag

    Args:
        root (Path): library root
        name (str): file name
        tag (str): tag
        session_factory (SessionFactory): test database
    Returns:
        str: path
    """
    path = root / "2026-12-01" / "uploads" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"audio")
    with session_factory() as db:
        if db.get(Tag, tag) is None:
            db.add(Tag(name=tag, color="#000"))
        db.add(TagFile(file=str(path), tag=tag))
        db.commit()
    return str(path)


def test_tagged_audio_and_video_become_meetings_once(
    session_factory: SessionFactory, library_root: Path
) -> None:
    call = library_file(library_root, "call.mp3", TAG, session_factory)
    video = library_file(library_root, "demo.mp4", TAG, session_factory)
    library_file(library_root, "notes.md", TAG, session_factory)
    library_file(library_root, "other.mp3", "Other", session_factory)
    files = tagged.tagged_media(TAG)
    assert files == [call, video]
    assert tagged.sync_tagged(files) == 2
    assert tagged.sync_tagged(files) == 0
    listed = store.list_meetings(set(files))
    assert {item.library_file for item in listed} == {call, video}
    assert all(item.status == store.STATUS_NEW for item in listed)
    assert listed[0].created == datetime(2026, 12, 1).isoformat()


def test_untagged_file_leaves_the_list_but_keeps_its_transcript(
    session_factory: SessionFactory, library_root: Path
) -> None:
    call = library_file(library_root, "call.mp3", TAG, session_factory)
    tagged.sync_tagged([call])
    assert store.list_meetings(set()) == []
    tagged.sync_tagged([call])
    assert len(store.list_meetings({call})) == 1


def test_no_tag_lists_nothing() -> None:
    assert tagged.tagged_media("") == []


def test_saved_copies_are_not_listed_twice(session_factory: SessionFactory, library_root: Path) -> None:
    saved = library_file(library_root, "weekly.mp3", TAG, session_factory)
    meeting_id = store.create_live()
    store.mark_saved(meeting_id, [saved])
    assert tagged.sync_tagged([saved]) == 0


def test_files_find_their_meeting(session_factory: SessionFactory, library_root: Path) -> None:
    call = library_file(library_root, "call.mp3", TAG, session_factory)
    saved = library_file(library_root, "weekly.mp3", TAG, session_factory)
    tagged.sync_tagged([call])
    call_id = store.list_meetings({call})[0].id
    live_id = store.create_live()
    store.mark_saved(live_id, [saved])
    assert store.find_by_file(call) == call_id
    assert store.find_by_file(saved) == live_id
    assert store.find_by_file(str(library_root / "other.mp3")) is None


def test_library_meeting_transcribes_in_place_and_saves_only_markdown(
    session_factory: SessionFactory, library_root: Path
) -> None:
    call = library_file(library_root, "call.mp3", TAG, session_factory)
    tagged.sync_tagged([call])
    meeting = store.list_meetings({call})[0]
    assert store.audio_path(store.get_meeting(meeting.id)) == Path(call)
    store.store_result(meeting.id, [Segment(0.0, 1.0, "Hi.", "SPEAKER_00")], "en", 1.0)
    request = library.SaveRequest("call", date(2026, 12, 1), "uploads", [], [])
    paths = library.save(meeting.id, request, lambda path: None, lambda path: None)
    assert paths == [call, str(Path(call).with_suffix(".md"))]
    assert Path(call).read_bytes() == b"audio"
    with session_factory() as db:
        assert db.get(Transcription, call) is not None
    store.delete(meeting.id)
    assert Path(call).exists()


def test_final_pass_of_a_library_file_fills_its_library_transcription(
    session_factory: SessionFactory, library_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    call = library_file(library_root, "call.mp3", TAG, session_factory)
    tagged.sync_tagged([call])
    meeting_id = store.list_meetings({call})[0].id
    result = FinalResult("en", 2.0, [Segment(0.0, 2.0, "Hello.", "SPEAKER_00")], [])
    monkeypatch.setattr(manager_module, "run_final_pass", lambda audio, config, progress: result)
    with session_factory() as db:
        MeetingManager.process(meeting_id, db)
        db.commit()
    with session_factory() as db:
        row = db.get(Transcription, call)
        assert row is not None and row.transcription == "[00:00:00] Speaker 1: Hello."


def test_sync_reads_known_files_once(
    session_factory: SessionFactory, library_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Read the files already shown once per sync, not once per tagged file (slow list)

    Args:
        session_factory (SessionFactory): test database
        library_root (Path): library root
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    files = [library_file(library_root, f"call-{index}.mp3", TAG, session_factory) for index in range(5)]
    calls: list[int] = []
    original = tagged.known_files

    def counted() -> set[str]:
        """
        Count the calls of known_files

        Returns:
            set[str]: library paths
        """
        calls.append(1)
        return original()

    monkeypatch.setattr(tagged, "known_files", counted)
    assert tagged.sync_tagged(files) == 5
    assert len(calls) == 1


def test_list_skips_transcripts_and_notes(session_factory: SessionFactory, library_root: Path) -> None:
    """
    List meetings without reading their transcripts and notes (large JSON)

    Args:
        session_factory (SessionFactory): test database
        library_root (Path): library root
    Returns:
        None
    """
    meeting_id = store.create_live("Weekly")
    store.store_result(meeting_id, [Segment(0.0, 1.0, "Hello.", "SPEAKER_00")], "en", 1.0)
    store.save_note(meeting_id, "summary", "Short.")
    statements: list[str] = []
    engine = session_factory().get_bind()
    listener = lambda *args: statements.append(str(args[2]))
    event.listen(engine, "before_cursor_execute", listener)
    try:
        listed = store.list_meetings(set())
    finally:
        event.remove(engine, "before_cursor_execute", listener)
    assert [item.title for item in listed] == ["Weekly"]
    selects = " ".join(statement for statement in statements if "FROM meeting" in statement)
    assert "meeting.title" in selects
    assert not any(column in selects for column in ("meeting.segments", "meeting.live_segments", "meeting.notes"))
