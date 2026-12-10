import io
from pathlib import Path

import pytest
from conftest import SessionFactory

from controllers.JobManager import JobTaskInfo
from controllers.MeetingManager import MeetingManager
from controllers.meetings import store
from views import transcription


def task(file: str, added: str) -> JobTaskInfo:
    """
    Build a task run

    Args:
        file (str): file or meeting id
        added (str): date
    Returns:
        JobTaskInfo: task
    """
    return JobTaskInfo(file=file, state="PENDING", added=added, completed=None, result=None)


def test_meeting_passes_join_the_transcription_list_with_their_title(
    session_factory: SessionFactory, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(store, "MEETINGS_ROOT", tmp_path)
    meeting_id = store.create_upload("Weekly sync.mp3", io.BytesIO(b"x"))
    rows = transcription.merged_tasks(
        [task("/shared/a.mp3", "2026-12-10 10:00:00")],
        [task(meeting_id, "2026-12-10 11:00:00"), task("gone", "2026-12-09 09:00:00")],
    )
    assert [row["file"] for row in rows] == [meeting_id, "/shared/a.mp3", "gone"]
    assert rows[0]["label"] == "Meeting: Weekly sync" and rows[0]["kind"] == "meeting"
    assert "label" not in rows[1]
    assert rows[2]["label"] == "Meeting: (deleted meeting)"


def test_running_meeting_shows_its_title(
    session_factory: SessionFactory, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(store, "MEETINGS_ROOT", tmp_path)
    meeting_id = store.create_upload("Call.mp3", io.BytesIO(b"x"))
    assert transcription.running_item() is None
    monkeypatch.setattr(MeetingManager, "in_progress_file", meeting_id)
    assert transcription.running_item() == "Meeting: Call"
