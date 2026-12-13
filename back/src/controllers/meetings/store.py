"""Meeting rows and folders: creation, live chunks, edits, views, deletion."""

import json
import logging
import shutil
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import BinaryIO, Collection, Dict, List, Mapping, Optional, Tuple, cast

from sqlalchemy.orm import Session, load_only

from controllers.meetings import voice_store
from controllers.meetings.audio_store import (
    LIVE_AUDIO_NAME,
    SAMPLE_WIDTH,
    append_pcm,
    pending_path,
    pending_sequences,
    seconds_of,
    store_pending,
)
from controllers.meetings.progress import PROGRESS_FILE_NAME
from controllers.meetings.speaker_refs import (
    NameGuess,
    display_names,
    resolve_refs,
    speaker_labels,
    tokenize_names,
)
from controllers.meetings.transcript import Segment, segment_from_dict
from controllers.meetings.voiceprints import Vector, dump_json, load_scores
from db import Contact, Meeting, get_db
from utils import guess_mime

logger = logging.getLogger(__name__)

MEETINGS_ROOT = Path("/shared/.meetings")
NOTES_PROGRESS_FILE_NAME = "notes-progress.json"
UPLOAD_AUDIO_STEM = "original"
SOURCE_LIVE = "live"
SOURCE_UPLOAD = "upload"
SOURCE_LIBRARY = "library"
STATUS_NEW = "new"
STATUS_RECORDING = "recording"
STATUS_INTERRUPTED = "interrupted"
STATUS_PROCESSING = "processing"
STATUS_READY = "ready"
STATUS_FAILED = "failed"
MEDIA_AUDIO = "audio"
MEDIA_VIDEO = "video"
VIDEO_MIME_PREFIX = "video/"
# A recording without new audio for this long was cut off (tab closed, crash, network).
INTERRUPTED_AFTER = timedelta(seconds=20)
# Largest accepted chunk: 10 s of 16 kHz mono 16-bit audio.
MAX_CHUNK_BYTES = 10 * 16000 * SAMPLE_WIDTH
MAX_TITLE_LENGTH = 255
MAX_SPEAKER_NAME_LENGTH = 80
# Columns a list entry needs: never the transcripts or notes (large JSON).
SUMMARY_COLUMNS = (
    Meeting.id,
    Meeting.title,
    Meeting.created,
    Meeting.source,
    Meeting.status,
    Meeting.last_chunk_at,
    Meeting.duration,
    Meeting.saved_files,
    Meeting.library_file,
)


class MeetingNotFoundError(LookupError):
    """Raised when no meeting has the given id."""


class MeetingStateError(ValueError):
    """Raised when an action does not fit the meeting (bad chunk, wrong source or status)."""


@dataclass(frozen=True)
class ChunkResult:
    """Outcome of one received chunk."""

    sequence: int
    duplicate: bool
    next_chunk: int


@dataclass(frozen=True)
class MeetingSummary:
    """Meeting as listed."""

    id: str
    title: str
    created: str
    source: str
    status: str
    duration: float
    saved: bool
    library_file: Optional[str]


@dataclass(frozen=True)
class MeetingView:
    """Meeting as shown on its page."""

    id: str
    title: str
    created: str
    source: str
    status: str
    duration: float
    language: Optional[str]
    original_name: Optional[str]
    library_file: Optional[str]
    # "video" when the file carries a picture (upload or library), else "audio".
    media: str
    next_chunk: int
    # True while the lines come from live transcription (final pass not done).
    live: bool
    segments: List[Dict[str, object]]
    tentative: str
    speakers: Dict[str, str]
    # Names guessed from the transcript: {label: {name, evidence}}.
    speaker_guesses: Dict[str, Dict[str, str]]
    # People linked to speakers: {label: contact id}.
    speaker_contacts: Dict[str, str]
    # People linked by voice, not confirmed yet: {label: similarity}.
    speaker_matches: Dict[str, float]
    saved_files: List[str]
    error: Optional[str]
    task_running: bool = False
    # Final pass progress {stage, fraction, eta_seconds, step, steps}, None when not running.
    progress: Optional[Dict[str, object]] = None
    # AI notes {kind: markdown}, their job state and progress.
    notes: Dict[str, str] = field(default_factory=dict)
    notes_running: bool = False
    notes_progress: Optional[Dict[str, object]] = None
    notes_error: Optional[str] = None


_locks_guard = threading.Lock()
_locks: Dict[str, threading.Lock] = {}


def meeting_lock(meeting_id: str) -> threading.Lock:
    """
    Get the lock serializing chunk writes of a meeting

    Args:
        meeting_id (str): meeting id
    Returns:
        threading.Lock: lock
    """
    with _locks_guard:
        return _locks.setdefault(meeting_id, threading.Lock())


def folder_of(meeting_id: str) -> Path:
    """
    Get the working folder of a meeting

    Args:
        meeting_id (str): meeting id
    Returns:
        Path: folder under MEETINGS_ROOT
    """
    return MEETINGS_ROOT / meeting_id


def progress_path(meeting_id: str) -> Path:
    """
    Get the progress file of a meeting's final pass

    Args:
        meeting_id (str): meeting id
    Returns:
        Path: progress file in the meeting folder
    """
    return folder_of(meeting_id) / PROGRESS_FILE_NAME


def audio_path(meeting: Meeting) -> Path:
    """
    Get the audio file of a meeting

    Args:
        meeting (Meeting): meeting row
    Returns:
        Path: recording, uploaded copy, or the library file itself
    """
    if meeting.library_file:
        return Path(meeting.library_file)
    return folder_of(meeting.id) / meeting.audio_name


def media_of(meeting: Meeting) -> str:
    """
    Tell whether a meeting's file is a video or audio only

    Args:
        meeting (Meeting): meeting row
    Returns:
        str: MEDIA_VIDEO for a video file, else MEDIA_AUDIO (live recordings are audio)
    """
    if meeting.source == SOURCE_LIVE:
        return MEDIA_AUDIO
    is_video = guess_mime(audio_path(meeting).name).startswith(VIDEO_MIME_PREFIX)
    return MEDIA_VIDEO if is_video else MEDIA_AUDIO


def require(db: Session, meeting_id: str) -> Meeting:
    """
    Load a meeting row

    Args:
        db (Session): session
        meeting_id (str): meeting id
    Returns:
        Meeting: row
    Raises:
        MeetingNotFoundError: when missing
    """
    meeting = db.get(Meeting, meeting_id)
    if meeting is None:
        raise MeetingNotFoundError(f"Meeting {meeting_id} not found.")
    return meeting


def default_title(now: datetime) -> str:
    """
    Name a new meeting after its start

    Args:
        now (datetime): start
    Returns:
        str: title
    """
    return f"Meeting {now:%Y-%m-%d %H:%M}"


# MARK: Creation


def create_live(title: Optional[str] = None) -> str:
    """
    Create a meeting recorded in the browser

    Args:
        title (Optional[str]): title, default from the date
    Returns:
        str: meeting id
    """
    now = datetime.now()
    with get_db() as db:
        meeting = Meeting(
            title=(title or default_title(now))[:MAX_TITLE_LENGTH],
            created=now,
            source=SOURCE_LIVE,
            status=STATUS_RECORDING,
            audio_name=LIVE_AUDIO_NAME,
            last_chunk_at=now,
        )
        db.add(meeting)
        db.flush()
        folder_of(meeting.id).mkdir(parents=True, exist_ok=True)
        db.commit()
        return meeting.id


def upload_name(filename: str) -> str:
    """
    Name the stored copy of an uploaded file (keeps its extension)

    Args:
        filename (str): uploaded file name
    Returns:
        str: "original.<ext>"
    """
    return UPLOAD_AUDIO_STEM + Path(filename).suffix.lower()


def create_upload(filename: str, content: BinaryIO) -> str:
    """
    Create a meeting from an uploaded audio or video file

    Args:
        filename (str): uploaded file name
        content (BinaryIO): file content
    Returns:
        str: meeting id
    """
    now = datetime.now()
    with get_db() as db:
        meeting = Meeting(
            title=(Path(filename).stem or default_title(now))[:MAX_TITLE_LENGTH],
            created=now,
            source=SOURCE_UPLOAD,
            status=STATUS_PROCESSING,
            audio_name=upload_name(filename),
            original_name=filename[:MAX_TITLE_LENGTH],
        )
        db.add(meeting)
        db.flush()
        folder_of(meeting.id).mkdir(parents=True, exist_ok=True)
        with audio_path(meeting).open("wb") as target:
            shutil.copyfileobj(content, target)
        db.commit()
        return meeting.id


# MARK: Live chunks


def validate_chunk(sequence: int, data: bytes) -> None:
    """
    Check a received chunk

    Args:
        sequence (int): chunk number
        data (bytes): PCM data
    Returns:
        None
    Raises:
        MeetingStateError: when the number or the size is wrong
    """
    if sequence < 0:
        raise MeetingStateError("Chunk numbers start at 0.")
    if not data or len(data) % SAMPLE_WIDTH or len(data) > MAX_CHUNK_BYTES:
        raise MeetingStateError(f"Chunk {sequence} has a bad size ({len(data)} bytes).")


def append_chunk(meeting: Meeting, data: bytes) -> None:
    """
    Write the next chunk into the recording and advance the counters

    Args:
        meeting (Meeting): meeting row (committed by the caller)
        data (bytes): PCM data
    Returns:
        None
    """
    meeting.audio_bytes = append_pcm(audio_path(meeting), data, meeting.audio_bytes)
    meeting.next_chunk += 1
    meeting.duration = seconds_of(meeting.audio_bytes)


def drain_pending(db: Session, meeting: Meeting, skip_gaps: bool) -> None:
    """
    Append chunks that were waiting for an earlier one

    Args:
        db (Session): session, committed after each chunk
        meeting (Meeting): meeting row
        skip_gaps (bool): also append chunks after a missing one (stop, resume)
    Returns:
        None
    """
    folder = folder_of(meeting.id)
    for sequence in pending_sequences(folder):
        path = pending_path(folder, sequence)
        if sequence < meeting.next_chunk:
            path.unlink(missing_ok=True)
            continue
        if sequence > meeting.next_chunk and not skip_gaps:
            return
        meeting.next_chunk = sequence
        append_chunk(meeting, path.read_bytes())
        db.commit()
        path.unlink(missing_ok=True)


def receive_chunk(meeting_id: str, sequence: int, data: bytes) -> ChunkResult:
    """
    Store a chunk of live audio once, whatever the order or the number of resends

    Args:
        meeting_id (str): meeting id
        sequence (int): chunk number
        data (bytes): 16 kHz mono 16-bit PCM
    Returns:
        ChunkResult: whether it was new and the next expected chunk
    Raises:
        MeetingStateError: when the chunk is invalid or the meeting is not live
    """
    validate_chunk(sequence, data)
    with meeting_lock(meeting_id), get_db() as db:
        meeting = require(db, meeting_id)
        if meeting.source != SOURCE_LIVE:
            raise MeetingStateError("Only live meetings take audio chunks.")
        folder = folder_of(meeting_id)
        duplicate = sequence < meeting.next_chunk or pending_path(folder, sequence).exists()
        if not duplicate and sequence > meeting.next_chunk:
            store_pending(folder, sequence, data)
        elif not duplicate:
            append_chunk(meeting, data)
            db.commit()
            drain_pending(db, meeting, skip_gaps=False)
        meeting.last_chunk_at = datetime.now()
        db.commit()
        return ChunkResult(sequence, duplicate, meeting.next_chunk)


def flush_pending(meeting_id: str) -> int:
    """
    Append every waiting chunk, skipping chunks lost for good

    Args:
        meeting_id (str): meeting id
    Returns:
        int: next expected chunk
    """
    with meeting_lock(meeting_id), get_db() as db:
        meeting = require(db, meeting_id)
        drain_pending(db, meeting, skip_gaps=True)
        db.commit()
        return meeting.next_chunk


def set_status(meeting_id: str, status: str, error: Optional[str] = None) -> None:
    """
    Change the status of a meeting

    Args:
        meeting_id (str): meeting id
        status (str): new status
        error (Optional[str]): failure message
    Returns:
        None
    """
    with get_db() as db:
        meeting = require(db, meeting_id)
        meeting.status = status
        meeting.error = error
        if status == STATUS_RECORDING:
            meeting.last_chunk_at = datetime.now()
        db.commit()


# MARK: Edits


def rename(meeting_id: str, title: str) -> None:
    """
    Rename a meeting

    Args:
        meeting_id (str): meeting id
        title (str): new title
    Returns:
        None
    Raises:
        MeetingStateError: when the title is empty
    """
    cleaned = title.strip()
    if not cleaned:
        raise MeetingStateError("The title cannot be empty.")
    with get_db() as db:
        require(db, meeting_id).title = cleaned[:MAX_TITLE_LENGTH]
        db.commit()


def rename_speakers(meeting_id: str, names: Mapping[str, str]) -> Dict[str, str]:
    """
    Name speakers (an empty name goes back to the default)

    Args:
        meeting_id (str): meeting id
        names (Mapping[str, str]): {label: name}
    Returns:
        Dict[str, str]: every stored name
    """
    with get_db() as db:
        meeting = require(db, meeting_id)
        stored = load_names(meeting.speakers)
        for label, name in names.items():
            cleaned = name.strip()[:MAX_SPEAKER_NAME_LENGTH]
            if cleaned:
                stored[label] = cleaned
            else:
                stored.pop(label, None)
        guesses = load_guesses(meeting.speaker_guesses)
        links = load_names(meeting.speaker_contacts)
        meeting.speakers = json.dumps(stored)
        meeting.speaker_guesses = dump_guesses({key: value for key, value in guesses.items() if key not in names})
        meeting.speaker_contacts = json.dumps({key: value for key, value in links.items() if key not in names})
        scores = load_scores(meeting.speaker_matches)
        meeting.speaker_matches = dump_json({key: value for key, value in scores.items() if key not in names})
        for label in names:
            voice_store.drop_print(db, meeting_id, label)
        db.commit()
        return stored


def save_guesses(meeting_id: str, guesses: Mapping[str, NameGuess]) -> None:
    """
    Replace the guessed speaker names of a meeting

    Args:
        meeting_id (str): meeting id
        guesses (Mapping[str, NameGuess]): guess per label
    Returns:
        None
    """
    with get_db() as db:
        require(db, meeting_id).speaker_guesses = dump_guesses(guesses)
        db.commit()


def dump_guesses(guesses: Mapping[str, NameGuess]) -> Optional[str]:
    """
    Serialize guessed names

    Args:
        guesses (Mapping[str, NameGuess]): guess per label
    Returns:
        Optional[str]: JSON, None when empty
    """
    return json.dumps({label: guess.to_dict() for label, guess in guesses.items()}) if guesses else None


def store_result(
    meeting_id: str,
    segments: List[Segment],
    language: Optional[str],
    duration: float,
    voices: Optional[Mapping[str, Vector]] = None,
) -> None:
    """
    Store the final transcript; speaker names, links and guesses reset as labels are recomputed

    Args:
        meeting_id (str): meeting id
        segments (List[Segment]): final lines
        language (Optional[str]): detected language
        duration (float): audio length in seconds
        voices (Optional[Mapping[str, Vector]]): voice vector per new label, None for none
    Returns:
        None
    """
    with get_db() as db:
        meeting = require(db, meeting_id)
        meeting.segments = json.dumps([segment.to_dict() for segment in segments])
        meeting.language = language
        meeting.duration = duration
        meeting.speakers = None
        meeting.speaker_contacts = None
        meeting.speaker_guesses = None
        meeting.speaker_matches = None
        meeting.speaker_voices = dump_json(voices or {})
        voice_store.detach_prints(db, meeting_id)
        meeting.status = STATUS_READY
        meeting.error = None
        db.commit()


def store_live_segments(meeting_id: str, segments: List[Segment]) -> None:
    """
    Store the live transcript lines

    Args:
        meeting_id (str): meeting id
        segments (List[Segment]): live lines
    Returns:
        None
    """
    with get_db() as db:
        meeting = db.get(Meeting, meeting_id)
        if meeting is None:
            return
        meeting.live_segments = json.dumps([segment.to_dict() for segment in segments])
        db.commit()


def mark_saved(meeting_id: str, paths: List[str]) -> None:
    """
    Remember the library files written for a meeting

    Args:
        meeting_id (str): meeting id
        paths (List[str]): library paths
    Returns:
        None
    """
    with get_db() as db:
        require(db, meeting_id).saved_files = json.dumps(paths)
        db.commit()


def delete(meeting_id: str) -> None:
    """
    Delete a meeting and its folder (library copies stay)

    Args:
        meeting_id (str): meeting id
    Returns:
        None
    """
    with meeting_lock(meeting_id), get_db() as db:
        db.delete(require(db, meeting_id))
        db.commit()
    shutil.rmtree(folder_of(meeting_id), ignore_errors=True)


# MARK: Views


def load_names(raw: Optional[str]) -> Dict[str, str]:
    """
    Read stored speaker names

    Args:
        raw (Optional[str]): JSON {label: name}
    Returns:
        Dict[str, str]: names (empty when unset or unreadable)
    """
    try:
        data = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        logger.warning("Unreadable speaker names: %s", raw)
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(key): str(value) for key, value in data.items()}


def load_guesses(raw: Optional[str]) -> Dict[str, NameGuess]:
    """
    Read stored guessed speaker names

    Args:
        raw (Optional[str]): JSON {label: {name, evidence}}
    Returns:
        Dict[str, NameGuess]: guesses (empty when unset or unreadable)
    """
    try:
        data = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        logger.warning("Unreadable speaker guesses: %s", raw)
        return {}
    if not isinstance(data, dict):
        return {}
    return {
        str(label): NameGuess(str(item.get("name", "")), str(item.get("evidence", "")))
        for label, item in data.items()
        if isinstance(item, dict) and item.get("name")
    }


def speaker_names(meeting: Meeting) -> Dict[str, str]:
    """
    Get the shown name of each speaker: given by the user, else guessed ("Ada?")

    Args:
        meeting (Meeting): meeting row
    Returns:
        Dict[str, str]: name per label
    """
    return display_names(given_names(meeting), load_guesses(meeting.speaker_guesses))


def given_names(meeting: Meeting) -> Dict[str, str]:
    """
    Get the names given to speakers: the linked person's current name, else the typed name

    Args:
        meeting (Meeting): meeting row
    Returns:
        Dict[str, str]: name per label (a deleted person keeps their last known name)
    """
    names = load_names(meeting.speakers)
    links = load_names(meeting.speaker_contacts)
    if not links:
        return names
    with get_db() as db:
        rows = cast(
            List[Tuple[str, Optional[str]]],
            db.query(Contact.id, Contact.name).filter(Contact.id.in_(set(links.values()))).all(),
        )
    current = {str(contact_id): name for contact_id, name in rows if name}
    names.update({label: current[contact] for label, contact in links.items() if contact in current})
    return names


def referenced_notes(meeting: Meeting) -> Dict[str, str]:
    """
    Get the AI notes with speaker references, also in notes written before references existed

    Args:
        meeting (Meeting): meeting row
    Returns:
        Dict[str, str]: {kind: markdown with {{SPEAKER_00}} references}
    """
    labels = speaker_labels(load_segments(meeting.segments) or load_segments(meeting.live_segments))
    names = speaker_names(meeting)
    return {kind: tokenize_names(text, labels, names) for kind, text in load_notes(meeting.notes).items()}


def resolved_notes(meeting: Meeting) -> Dict[str, str]:
    """
    Get the AI notes with the current speaker names in place of their references

    Args:
        meeting (Meeting): meeting row
    Returns:
        Dict[str, str]: {kind: markdown}
    """
    names = speaker_names(meeting)
    return {kind: resolve_refs(text, names) for kind, text in referenced_notes(meeting).items()}


def load_segments(raw: Optional[str]) -> List[Segment]:
    """
    Read stored transcript lines

    Args:
        raw (Optional[str]): JSON list
    Returns:
        List[Segment]: lines (empty when unset or unreadable)
    """
    try:
        data = json.loads(raw) if raw else []
        return [segment_from_dict(item) for item in data]
    except (json.JSONDecodeError, TypeError, ValueError, AttributeError):
        logger.warning("Unreadable meeting segments.")
        return []


def load_paths(raw: Optional[str]) -> List[str]:
    """
    Read stored library paths

    Args:
        raw (Optional[str]): JSON list
    Returns:
        List[str]: paths
    """
    try:
        data = json.loads(raw) if raw else []
    except json.JSONDecodeError:
        return []
    return [str(item) for item in data] if isinstance(data, list) else []


def shown_status(meeting: Meeting, now: datetime) -> str:
    """
    Get the status shown to the user (a silent recording is interrupted)

    Args:
        meeting (Meeting): meeting row
        now (datetime): current time
    Returns:
        str: status
    """
    if meeting.status != STATUS_RECORDING:
        return meeting.status
    last = meeting.last_chunk_at or meeting.created
    return STATUS_INTERRUPTED if now - last > INTERRUPTED_AFTER else STATUS_RECORDING


def summary_of(meeting: Meeting, now: datetime) -> MeetingSummary:
    """
    Build the list entry of a meeting

    Args:
        meeting (Meeting): meeting row
        now (datetime): current time
    Returns:
        MeetingSummary: entry
    """
    return MeetingSummary(
        id=meeting.id,
        title=meeting.title,
        created=meeting.created.isoformat(),
        source=meeting.source,
        status=shown_status(meeting, now),
        duration=meeting.duration,
        saved=bool(load_paths(meeting.saved_files)),
        library_file=meeting.library_file,
    )


def list_meetings(tagged: Collection[str]) -> List[MeetingSummary]:
    """
    List meetings; library ones only while their file carries the linked tag

    Args:
        tagged (Collection[str]): library files carrying the linked tag
    Returns:
        List[MeetingSummary]: newest first
    """
    now = datetime.now()
    with get_db() as db:
        rows = db.query(Meeting).options(load_only(*SUMMARY_COLUMNS)).order_by(Meeting.created.desc()).all()
        return [
            summary_of(row, now)
            for row in rows
            if row.library_file is None or row.library_file in tagged
        ]


def view_of(meeting: Meeting, tentative: str, now: datetime) -> MeetingView:
    """
    Build the page view of a meeting

    Args:
        meeting (Meeting): meeting row
        tentative (str): unconfirmed live words
        now (datetime): current time
    Returns:
        MeetingView: view
    """
    final = load_segments(meeting.segments)
    lines = final or load_segments(meeting.live_segments)
    return MeetingView(
        id=meeting.id,
        title=meeting.title,
        created=meeting.created.isoformat(),
        source=meeting.source,
        status=shown_status(meeting, now),
        duration=meeting.duration,
        language=meeting.language,
        original_name=meeting.original_name,
        library_file=meeting.library_file,
        media=media_of(meeting),
        next_chunk=meeting.next_chunk,
        live=not final,
        segments=[segment.to_dict() for segment in lines],
        tentative=tentative if not final else "",
        speakers=given_names(meeting),
        speaker_contacts=load_names(meeting.speaker_contacts),
        speaker_matches=load_scores(meeting.speaker_matches),
        speaker_guesses={label: guess.to_dict() for label, guess in load_guesses(meeting.speaker_guesses).items()},
        saved_files=load_paths(meeting.saved_files),
        error=meeting.error,
        notes=referenced_notes(meeting),
    )


def get_view(meeting_id: str, tentative: str = "") -> MeetingView:
    """
    Get the page view of a meeting

    Args:
        meeting_id (str): meeting id
        tentative (str): unconfirmed live words
    Returns:
        MeetingView: view
    """
    with get_db() as db:
        return view_of(require(db, meeting_id), tentative, datetime.now())


def get_meeting(meeting_id: str) -> Meeting:
    """
    Load a detached meeting row

    Args:
        meeting_id (str): meeting id
    Returns:
        Meeting: row (read only)
    """
    with get_db() as db:
        meeting = require(db, meeting_id)
        db.expunge(meeting)
        return meeting


def find_by_file(path: str) -> Optional[str]:
    """
    Find the meeting of a library file: transcribed in place, else saved there

    Args:
        path (str): library path
    Returns:
        Optional[str]: meeting id, None when no meeting has the file
    """
    with get_db() as db:
        linked = db.query(Meeting.id).filter(Meeting.library_file == path).first()
        if linked is not None:
            return linked.id
        rows = db.query(Meeting.id, Meeting.saved_files).filter(Meeting.saved_files.isnot(None)).all()
    return next((row.id for row in rows if path in load_paths(row.saved_files)), None)


def titles_of(meeting_ids: Collection[str]) -> Dict[str, str]:
    """
    Get the titles of some meetings

    Args:
        meeting_ids (Collection[str]): meeting ids
    Returns:
        Dict[str, str]: title per id (deleted meetings missing)
    """
    if not meeting_ids:
        return {}
    with get_db() as db:
        rows = db.query(Meeting.id, Meeting.title).filter(Meeting.id.in_(list(meeting_ids))).all()
    return {row.id: row.title for row in rows}


def notes_progress_path(meeting_id: str) -> Path:
    """
    Get the progress file of a meeting's AI notes

    Args:
        meeting_id (str): meeting id
    Returns:
        Path: progress file in the meeting folder
    """
    return folder_of(meeting_id) / NOTES_PROGRESS_FILE_NAME


def load_notes(raw: Optional[str]) -> Dict[str, str]:
    """
    Read stored AI notes

    Args:
        raw (Optional[str]): JSON {kind: markdown}
    Returns:
        Dict[str, str]: notes (empty when unset or unreadable)
    """
    try:
        data = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        return {}
    return {str(key): str(value) for key, value in data.items()} if isinstance(data, dict) else {}


def save_note(meeting_id: str, kind: str, text: Optional[str]) -> None:
    """
    Store one AI note, or remove it

    Args:
        meeting_id (str): meeting id
        kind (str): note kind (summary, todos...)
        text (Optional[str]): markdown, None to remove
    Returns:
        None
    """
    with get_db() as db:
        meeting = require(db, meeting_id)
        notes = load_notes(meeting.notes)
        if text is None:
            notes.pop(kind, None)
        else:
            notes[kind] = text
        meeting.notes = json.dumps(notes)
        db.commit()


def clear_notes(meeting_id: str) -> None:
    """
    Remove every AI note of a meeting

    Args:
        meeting_id (str): meeting id
    Returns:
        None
    """
    with get_db() as db:
        require(db, meeting_id).notes = None
        db.commit()
