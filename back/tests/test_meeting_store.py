import io
import wave
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pytest
from conftest import SessionFactory

from controllers.meetings import audio_store, store
from controllers.meetings.audio_store import (
    WAV_HEADER_BYTES,
    append_pcm,
    read_samples,
)
from controllers.meetings.transcript import Segment
from db import Meeting

CHUNK = b"\x01\x00" * 100  # 100 samples


@pytest.fixture
def meetings_root(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """
    Keep meeting folders in a temporary directory

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
        tmp_path (Path): temporary directory
    Returns:
        Path: meetings root
    """
    root = tmp_path / "meetings"
    monkeypatch.setattr(store, "MEETINGS_ROOT", root)
    return root


def chunk(value: int) -> bytes:
    """
    Build a recognizable 100-sample chunk

    Args:
        value (int): sample value
    Returns:
        bytes: PCM data
    """
    return np.full(100, value, dtype="<i2").tobytes()


def samples_of(path: Path) -> list[int]:
    """
    Read every sample of a WAV file with the standard library

    Args:
        path (Path): WAV file
    Returns:
        list[int]: samples
    """
    with wave.open(str(path)) as reader:
        assert reader.getframerate() == 16000 and reader.getnchannels() == 1
        data = reader.readframes(reader.getnframes())
    return np.frombuffer(data, dtype="<i2").tolist()


def test_wav_stays_valid_after_each_append(tmp_path: Path) -> None:
    path = tmp_path / "audio.wav"
    written = append_pcm(path, chunk(1), 0)
    written = append_pcm(path, chunk(2), written)
    assert written == 400
    assert samples_of(path) == [1] * 100 + [2] * 100


def test_append_drops_a_half_written_chunk(tmp_path: Path) -> None:
    path = tmp_path / "audio.wav"
    written = append_pcm(path, chunk(1), 0)
    with path.open("ab") as file:
        file.write(b"\x09\x00" * 30)  # crash before the counters were stored
    append_pcm(path, chunk(2), written)
    assert samples_of(path) == [1] * 100 + [2] * 100


def test_read_samples_from_a_position(tmp_path: Path) -> None:
    path = tmp_path / "audio.wav"
    append_pcm(path, np.arange(32000, dtype="<i2").tobytes(), 0)
    samples = read_samples(path, 1.0, 64000)
    assert len(samples) == 16000
    assert samples[0] == pytest.approx(16000 / 32768)


def test_chunks_in_any_order_and_resent_are_stored_once(
    session_factory: SessionFactory, meetings_root: Path
) -> None:
    meeting_id = store.create_live()
    assert store.receive_chunk(meeting_id, 1, chunk(2)).next_chunk == 0
    assert store.receive_chunk(meeting_id, 1, chunk(2)).duplicate
    result = store.receive_chunk(meeting_id, 0, chunk(1))
    assert (result.duplicate, result.next_chunk) == (False, 2)
    assert store.receive_chunk(meeting_id, 0, chunk(1)).duplicate
    store.receive_chunk(meeting_id, 2, chunk(3))
    assert samples_of(meetings_root / meeting_id / "audio.wav") == [1] * 100 + [2] * 100 + [3] * 100
    meeting = store.get_meeting(meeting_id)
    assert meeting.audio_bytes == 600 and meeting.duration == pytest.approx(600 / 32000)
    assert audio_store.pending_sequences(meetings_root / meeting_id) == []


def test_flush_skips_a_chunk_lost_for_good(session_factory: SessionFactory, meetings_root: Path) -> None:
    meeting_id = store.create_live()
    store.receive_chunk(meeting_id, 0, chunk(1))
    store.receive_chunk(meeting_id, 2, chunk(3))
    assert store.flush_pending(meeting_id) == 3
    assert samples_of(meetings_root / meeting_id / "audio.wav") == [1] * 100 + [3] * 100


@pytest.mark.parametrize("data", [b"", b"\x01", b"\x00" * (store.MAX_CHUNK_BYTES + 2)])
def test_bad_chunks_are_refused(session_factory: SessionFactory, meetings_root: Path, data: bytes) -> None:
    meeting_id = store.create_live()
    with pytest.raises(store.MeetingStateError):
        store.receive_chunk(meeting_id, 0, data)


def test_uploaded_meetings_take_no_chunks(session_factory: SessionFactory, meetings_root: Path) -> None:
    meeting_id = store.create_upload("Call.MP3", io.BytesIO(b"id3"))
    assert (meetings_root / meeting_id / "original.mp3").read_bytes() == b"id3"
    with pytest.raises(store.MeetingStateError):
        store.receive_chunk(meeting_id, 0, CHUNK)


@pytest.mark.parametrize(
    ("filename", "media"),
    [("Call.MP4", store.MEDIA_VIDEO), ("call.webm", store.MEDIA_VIDEO), ("call.mp3", store.MEDIA_AUDIO)],
)
def test_uploads_tell_video_from_audio(
    session_factory: SessionFactory, meetings_root: Path, filename: str, media: str
) -> None:
    meeting_id = store.create_upload(filename, io.BytesIO(b"data"))
    assert store.get_view(meeting_id).media == media


def test_live_recordings_are_audio(session_factory: SessionFactory, meetings_root: Path) -> None:
    assert store.get_view(store.create_live()).media == store.MEDIA_AUDIO


def test_silent_recording_shows_as_interrupted(session_factory: SessionFactory, meetings_root: Path) -> None:
    meeting_id = store.create_live()
    meeting = store.get_meeting(meeting_id)
    assert store.shown_status(meeting, datetime.now()) == store.STATUS_RECORDING
    later = datetime.now() + store.INTERRUPTED_AFTER + timedelta(seconds=1)
    assert store.shown_status(meeting, later) == store.STATUS_INTERRUPTED


def test_final_result_replaces_live_lines_and_resets_names(
    session_factory: SessionFactory, meetings_root: Path
) -> None:
    meeting_id = store.create_live()
    store.store_live_segments(meeting_id, [Segment(0.0, 1.0, "live", "SPEAKER_00")])
    store.rename_speakers(meeting_id, {"SPEAKER_00": "Ann"})
    view = store.get_view(meeting_id, "and then")
    assert view.live and view.tentative == "and then" and view.speakers == {"SPEAKER_00": "Ann"}
    store.store_result(meeting_id, [Segment(0.0, 1.2, "final", "SPEAKER_01")], "en", 1.2)
    view = store.get_view(meeting_id, "ignored")
    assert not view.live and view.tentative == "" and view.speakers == {}
    assert view.segments == [{"start": 0.0, "end": 1.2, "text": "final", "speaker": "SPEAKER_01"}]
    assert view.status == store.STATUS_READY


def test_empty_speaker_name_goes_back_to_default(session_factory: SessionFactory, meetings_root: Path) -> None:
    meeting_id = store.create_live()
    store.rename_speakers(meeting_id, {"SPEAKER_00": "Ann", "SPEAKER_01": "Bo"})
    assert store.rename_speakers(meeting_id, {"SPEAKER_00": "  "}) == {"SPEAKER_01": "Bo"}


def test_delete_removes_row_and_folder(session_factory: SessionFactory, meetings_root: Path) -> None:
    meeting_id = store.create_live()
    store.receive_chunk(meeting_id, 0, CHUNK)
    store.delete(meeting_id)
    assert not (meetings_root / meeting_id).exists()
    with session_factory() as db:
        assert db.get(Meeting, meeting_id) is None
    with pytest.raises(store.MeetingNotFoundError):
        store.get_view(meeting_id)


def test_wav_header_size() -> None:
    assert len(audio_store.wav_header(0)) == WAV_HEADER_BYTES
