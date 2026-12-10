"""Save a meeting to the library: its audio and a Markdown transcript, with projects and tags."""

import logging
import re
import shutil
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Callable, List, Sequence, Set

from sqlalchemy.orm import Session

from controllers.meetings import store
from controllers.meetings.notes import sections_of
from controllers.meetings.transcript import to_markdown
from db import Meeting, Project, ProjectFile, Tag, TagFile, Transcription, get_db

logger = logging.getLogger(__name__)

LIBRARY_ROOT = Path("/shared")
MP3_BITRATE = "64k"
MARKDOWN_SUFFIX = ".md"
MP3_SUFFIX = ".mp3"
UNSAFE_NAME_CHARACTERS = re.compile(r'[/\\:?*"<>|]')
MAX_NAME_LENGTH = 150
MAX_NUMBERED_NAMES = 100
DEFAULT_FOLDER = "meetings"

FileHook = Callable[[str], None]


@dataclass(frozen=True)
class SaveRequest:
    """Where and how to save a meeting."""

    title: str
    day: date
    folder: str
    projects: Sequence[str]
    tags: Sequence[str]


def safe_name(title: str) -> str:
    """
    Turn a title into a file name

    Args:
        title (str): meeting title
    Returns:
        str: name without unsafe characters
    """
    cleaned = UNSAFE_NAME_CHARACTERS.sub("-", title.replace("?", "")).strip(" .")[:MAX_NAME_LENGTH]
    return cleaned or "Meeting"


def safe_folder(folder: str) -> str:
    """
    Check a library folder (one or more names, no way up)

    Args:
        folder (str): folder typed by the user
    Returns:
        str: cleaned folder
    Raises:
        ValueError: when the folder is empty or leaves the library
    """
    parts = [part.strip() for part in folder.replace("\\", "/").split("/") if part.strip()]
    if not parts or any(part in (".", "..") or part.startswith(".") for part in parts):
        raise ValueError(f"Invalid folder: {folder!r}")
    return "/".join(parts)


def free_path(directory: Path, stem: str, suffix: str, reusable: Set[str]) -> Path:
    """
    Pick a file path that overwrites nothing but a previous save of this meeting

    Args:
        directory (Path): target folder
        stem (str): file name without suffix
        suffix (str): extension
        reusable (Set[str]): paths written by an earlier save, free to overwrite
    Returns:
        Path: path
    Raises:
        FileExistsError: when every numbered name is taken
    """
    for number in range(1, MAX_NUMBERED_NAMES + 1):
        name = stem if number == 1 else f"{stem} ({number})"
        path = directory / f"{name}{suffix}"
        if not path.exists() or str(path) in reusable:
            return path
    raise FileExistsError(f"No free name for {stem}{suffix} in {directory}")


def write_audio(meeting: Meeting, target: Path) -> None:
    """
    Write the meeting audio: MP3 for live recordings, the original file for uploads,
    nothing for a library file (already there)

    Args:
        meeting (Meeting): meeting row
        target (Path): library path
    Returns:
        None
    """
    source = store.audio_path(meeting)
    if meeting.library_file:
        return
    if meeting.source != store.SOURCE_LIVE:
        shutil.copyfile(source, target)
        return
    from pydub import AudioSegment

    AudioSegment.from_wav(str(source)).export(str(target), format="mp3", bitrate=MP3_BITRATE)


def link_relations(db: Session, paths: Sequence[str], request: SaveRequest) -> None:
    """
    Attach the existing projects and tags of a request to saved files

    Args:
        db (Session): session
        paths (Sequence[str]): library paths
        request (SaveRequest): request
    Returns:
        None
    """
    projects = {row.name for row in db.query(Project).filter(Project.name.in_(request.projects))}
    tags = {row.name for row in db.query(Tag).filter(Tag.name.in_(request.tags))}
    for path in paths:
        linked_projects = {row.project for row in db.query(ProjectFile).filter(ProjectFile.file == path)}
        linked_tags = {row.tag for row in db.query(TagFile).filter(TagFile.file == path)}
        db.add_all(ProjectFile(file=path, project=name) for name in projects - linked_projects)
        db.add_all(TagFile(file=path, tag=name) for name in tags - linked_tags)


def store_transcription(db: Session, audio: str, text: str) -> None:
    """
    Give the saved audio its transcription so the library does not transcribe it again

    Args:
        db (Session): session
        audio (str): library path of the audio
        text (str): transcript
    Returns:
        None
    """
    db.query(Transcription).filter(Transcription.file == audio).delete()
    db.add(Transcription(file=audio, date=datetime.now(), transcription=text))


def plan_paths(meeting: Meeting, request: SaveRequest) -> List[Path]:
    """
    Choose the library paths of the audio and the transcript (a library file stays where it is)

    Args:
        meeting (Meeting): meeting row
        request (SaveRequest): request
    Returns:
        List[Path]: [audio, markdown]
    """
    directory = LIBRARY_ROOT / request.day.isoformat() / safe_folder(request.folder)
    directory.mkdir(parents=True, exist_ok=True)
    reusable = set(store.load_paths(meeting.saved_files))
    stem = safe_name(request.title)
    suffix = MP3_SUFFIX if meeting.source == store.SOURCE_LIVE else Path(meeting.audio_name).suffix
    audio = (
        Path(meeting.library_file)
        if meeting.library_file
        else free_path(directory, stem, suffix, reusable)
    )
    return [audio, free_path(directory, stem, MARKDOWN_SUFFIX, reusable)]


def save(meeting_id: str, request: SaveRequest, after_audio: FileHook, after_text: FileHook) -> List[str]:
    """
    Write the audio and the Markdown transcript of a meeting into the library

    Args:
        meeting_id (str): meeting id
        request (SaveRequest): title, date, folder, projects, tags
        after_audio (FileHook): called with the audio path once stored (jobs, recent files)
        after_text (FileHook): called with the transcript path once stored
    Returns:
        List[str]: [audio path, transcript path]
    Raises:
        ValueError: when the meeting has no transcript yet or the folder is invalid
    """
    meeting = store.get_meeting(meeting_id)
    segments = store.load_segments(meeting.segments) or store.load_segments(meeting.live_segments)
    if not segments:
        raise ValueError("This meeting has no transcript yet.")
    audio, text = plan_paths(meeting, request)
    markdown = to_markdown(
        request.title,
        meeting.created,
        segments,
        store.load_names(meeting.speakers),
        sections_of(store.load_notes(meeting.notes)),
    )
    write_audio(meeting, audio)
    text.write_text(markdown, encoding="utf-8")
    paths = [str(audio), str(text)]
    with get_db() as db:
        link_relations(db, paths, request)
        store_transcription(db, str(audio), markdown)
        db.commit()
    store.mark_saved(meeting_id, paths)
    after_audio(str(audio))
    after_text(str(text))
    return paths


def library_folders() -> List[str]:
    """
    List the folder names used in the library (second level under each date)

    Returns:
        List[str]: folder names, sorted
    """
    if not LIBRARY_ROOT.is_dir():
        return [DEFAULT_FOLDER]
    names = {
        child.name
        for day in LIBRARY_ROOT.iterdir()
        if day.is_dir() and not day.name.startswith(".")
        for child in day.iterdir()
        if child.is_dir() and not child.name.startswith(".")
    }
    return sorted(names | {DEFAULT_FOLDER})
