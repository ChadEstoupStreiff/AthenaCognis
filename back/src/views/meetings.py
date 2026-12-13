"""Meetings API: live recording chunks, uploads, final pass, edits, library save, model admin."""

import logging
import re
from dataclasses import asdict, replace
from datetime import date
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Tuple
from urllib.parse import quote

from fastapi import APIRouter, Header, HTTPException, Request, UploadFile
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool
from starlette.responses import Response, StreamingResponse

from controllers.MeetingManager import MeetingManager
from controllers.MeetingNotesManager import MeetingNotesManager
from controllers.meetings import (
    library,
    models,
    pdf,
    peaks,
    speaker_contacts,
    store,
    tagged,
)
from controllers.meetings.fetcher import ModelFetcher
from controllers.meetings.live import LiveTranscriber
from controllers.meetings.notes import selected_kinds
from controllers.meetings.progress import read_progress
from controllers.meetings.steps import StepPlan, StepsError, plan_steps
from controllers.PreviewManager import PreviewManager
from db import TaskStateEnum
from utils import guess_mime
from views.files import add_recent_added_file, queue_new_file_jobs
from views.settings import get_setting

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/meetings", tags=["Meetings"])

RANGE_HEADER = re.compile(r"^bytes=(\d*)-(\d*)$")
STREAM_BLOCK_BYTES = 256 * 1024
HTTP_PARTIAL_CONTENT = 206
HTTP_RANGE_NOT_SATISFIABLE = 416
LIVE_MEDIA_TYPE = "audio/wav"
FALLBACK_MEDIA_TYPE = "application/octet-stream"
PDF_MEDIA_TYPE = "application/pdf"
RESTART_STATUSES = (store.STATUS_READY, store.STATUS_FAILED)


class CreateBody(BaseModel):
    """New live meeting."""

    title: Optional[str] = None


class RenameBody(BaseModel):
    """New meeting title."""

    title: str


class SpeakersBody(BaseModel):
    """Speaker names by label."""

    names: Dict[str, str]


class SpeakerPersonBody(BaseModel):
    """Person of a speaker: picked from People, or a typed name (person of that name, else plain)."""

    contact_id: Optional[str] = None
    name: str = ""


class SaveBody(BaseModel):
    """Library save request."""

    title: str
    date: date
    folder: str
    projects: List[str] = []
    tags: List[str] = []


class PdfBody(BaseModel):
    """Parts of a meeting put in its PDF."""

    overview: bool = True
    speakers: bool = True
    notes: List[str] = []
    transcript: bool = False
    timestamps: bool = True

    def options(self) -> pdf.PdfOptions:
        """
        Convert to PDF options

        Returns:
            pdf.PdfOptions: parts wanted
        """
        return pdf.PdfOptions(self.overview, self.speakers, tuple(self.notes), self.transcript, self.timestamps)


class PdfSaveBody(PdfBody):
    """PDF written to the library."""

    date: date
    folder: str = library.DEFAULT_FOLDER


class CheckBody(BaseModel):
    """Token check request (unset fields use the settings)."""

    token: Optional[str] = None
    pipeline: Optional[str] = None


def setting_text(key: str) -> str:
    """
    Read a text setting

    Args:
        key (str): setting key
    Returns:
        str: value, empty when unset
    """
    value = get_setting(key)
    return value.strip() if isinstance(value, str) else ""


def chosen_pipeline(value: Optional[str] = None) -> str:
    """
    Get the pyannote pipeline to use

    Args:
        value (Optional[str]): requested pipeline, None for the setting
    Returns:
        str: pipeline repository
    """
    return models.pick(
        value or get_setting("meeting_pyannote_model"),
        models.PYANNOTE_MODELS,
        models.DEFAULT_PYANNOTE_MODEL,
    )


def not_found(error: LookupError) -> HTTPException:
    """
    Turn a missing meeting into a 404

    Args:
        error (LookupError): missing meeting or person
    Returns:
        HTTPException: 404
    """
    return HTTPException(status_code=404, detail=str(error))


def full_view(meeting_id: str) -> store.MeetingView:
    """
    Get a meeting view with its live words and job state

    Args:
        meeting_id (str): meeting id
    Returns:
        store.MeetingView: view
    Raises:
        HTTPException: 404 when missing
    """
    try:
        view = store.get_view(meeting_id, LiveTranscriber.tentative(meeting_id))
    except store.MeetingNotFoundError as error:
        raise not_found(error) from error
    running = MeetingManager.has_open_task(meeting_id)
    progress = read_progress(store.progress_path(meeting_id)) if running else None
    notes_running = MeetingNotesManager.has_open_task(meeting_id)
    return replace(
        view,
        task_running=running,
        progress=progress,
        notes_running=notes_running,
        notes_progress=read_progress(store.notes_progress_path(meeting_id)) if notes_running else None,
        notes_error=notes_failure(meeting_id),
    )


def notes_failure(meeting_id: str) -> Optional[str]:
    """
    Get why the last notes run failed

    Args:
        meeting_id (str): meeting id
    Returns:
        Optional[str]: error, None when the last run did not fail
    """
    tasks = MeetingNotesManager.get_tasks(meeting_id)
    if not tasks or tasks[0].state != TaskStateEnum.FAILED.value:
        return None
    return tasks[0].result


# MARK: Models


@router.get("/models")
def model_status() -> Dict[str, object]:
    """
    Describe the meeting models: choices, cache, download progress, terms pages

    Returns:
        Dict[str, object]: model admin state
    """
    return {
        "whisper_models": list(models.WHISPER_MODELS),
        "pyannote_models": list(models.PYANNOTE_MODELS),
        "terms_pages": models.terms_pages(chosen_pipeline()),
        "cached": [asdict(model) for model in models.cached_models()],
        "fetch": asdict(ModelFetcher.state),
        "gpu": models.has_cuda(),
    }


@router.post("/models/check")
def check_models_token(body: CheckBody) -> Dict[str, object]:
    """
    Check a Hugging Face token and its access to the gated pyannote repositories

    Args:
        body (CheckBody): token and pipeline, settings when unset
    Returns:
        Dict[str, object]: {user, access}
    Raises:
        HTTPException: 400 without token
    """
    token = (body.token or setting_text("meeting_hf_token")).strip()
    if not token:
        raise HTTPException(status_code=400, detail="Paste a Hugging Face token first.")
    user, access = models.check_token(token, chosen_pipeline(body.pipeline))
    return {"user": user, "access": [asdict(item) for item in access]}


@router.post("/models/refetch")
def refetch_models() -> Dict[str, object]:
    """
    Download the configured Whisper and pyannote models in the background

    Returns:
        Dict[str, object]: {started}
    """
    whisper = models.pick(
        get_setting("meeting_whisper_model"), models.WHISPER_MODELS, models.DEFAULT_WHISPER_MODEL
    )
    started = ModelFetcher.start(
        whisper, chosen_pipeline(), setting_text("meeting_hf_token"), LiveTranscriber.reset_models
    )
    return {"started": started}


@router.get("/folders")
def folders() -> Dict[str, object]:
    """
    List library folders and the default one of meetings ("meetings")

    Returns:
        Dict[str, object]: {folders, default}
    """
    return {"folders": library.library_folders(), "default": library.DEFAULT_FOLDER}


# MARK: Meetings


def linked_files() -> List[str]:
    """
    Add the library files carrying the linked tag as meetings, and list them

    Returns:
        List[str]: tagged audio and video files
    """
    files = tagged.tagged_media(setting_text("meeting_tag"))
    tagged.sync_tagged(files)
    return files


@router.get("")
def list_meetings() -> List[store.MeetingSummary]:
    """
    List meetings, newest first, with the library files carrying the linked tag

    Returns:
        List[store.MeetingSummary]: meetings
    """
    return store.list_meetings(set(linked_files()))


@router.get("/by-file")
def meeting_for_file(path: str) -> Dict[str, Optional[str]]:
    """
    Find the meeting of a library file carrying the linked tag (created when missing)

    Args:
        path (str): library path
    Returns:
        Dict[str, Optional[str]]: {id}, None when the file lacks the tag or is no audio or video
    """
    if path not in linked_files():
        return {"id": None}
    return {"id": store.find_by_file(path)}


@router.post("/process-new")
def process_new() -> Dict[str, int]:
    """
    Queue the final pass of every tagged library file not transcribed yet

    Returns:
        Dict[str, int]: {queued}
    """
    pending = [
        meeting.id
        for meeting in store.list_meetings(set(linked_files()))
        if meeting.status == store.STATUS_NEW
    ]
    return {"queued": sum(MeetingManager.request_pass(meeting_id) for meeting_id in pending)}


@router.post("")
def create_meeting(body: CreateBody) -> store.MeetingView:
    """
    Start a live meeting (audio arrives as chunks)

    Args:
        body (CreateBody): optional title
    Returns:
        store.MeetingView: new meeting
    """
    return full_view(store.create_live(body.title))


@router.post("/upload")
def upload_meeting(file: UploadFile) -> store.MeetingView:
    """
    Create a meeting from an audio or video file and queue its transcription

    Args:
        file (UploadFile): audio or video
    Returns:
        store.MeetingView: new meeting
    Raises:
        HTTPException: 400 for a file that is neither audio nor video
    """
    name = file.filename or "meeting"
    if not guess_mime(name).startswith(("audio/", "video/")):
        raise HTTPException(status_code=400, detail=f"{name} is not an audio or video file.")
    meeting_id = store.create_upload(name, file.file)
    MeetingManager.request_pass(meeting_id)
    return full_view(meeting_id)


@router.get("/{meeting_id}")
def get_meeting(meeting_id: str) -> store.MeetingView:
    """
    Get a meeting with its transcript

    Args:
        meeting_id (str): meeting id
    Returns:
        store.MeetingView: meeting
    """
    return full_view(meeting_id)


@router.patch("/{meeting_id}")
def rename_meeting(meeting_id: str, body: RenameBody) -> store.MeetingView:
    """
    Rename a meeting

    Args:
        meeting_id (str): meeting id
        body (RenameBody): title
    Returns:
        store.MeetingView: meeting
    Raises:
        HTTPException: 400 for an empty title, 404 when missing
    """
    try:
        store.rename(meeting_id, body.title)
    except store.MeetingStateError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except store.MeetingNotFoundError as error:
        raise not_found(error) from error
    return full_view(meeting_id)


@router.put("/{meeting_id}/speakers")
def rename_speakers(meeting_id: str, body: SpeakersBody) -> Dict[str, str]:
    """
    Name the speakers of a meeting

    Args:
        meeting_id (str): meeting id
        body (SpeakersBody): names by label
    Returns:
        Dict[str, str]: stored names
    Raises:
        HTTPException: 404 when missing
    """
    try:
        return store.rename_speakers(meeting_id, body.names)
    except store.MeetingNotFoundError as error:
        raise not_found(error) from error


@router.put("/{meeting_id}/speakers/{label}/person")
def link_speaker_person(meeting_id: str, label: str, body: SpeakerPersonBody) -> store.MeetingView:
    """
    Link a speaker to a person of People, or name it without one (a typed name nobody has)

    Args:
        meeting_id (str): meeting id
        label (str): speaker label
        body (SpeakerPersonBody): person picked, or name typed; both empty unlinks
    Returns:
        store.MeetingView: meeting
    Raises:
        HTTPException: 404 when the meeting or the picked person is missing
    """
    try:
        speaker_contacts.link_speaker(meeting_id, label, body.contact_id, body.name)
    except (store.MeetingNotFoundError, LookupError) as error:
        raise not_found(error) from error
    return full_view(meeting_id)


def accept_chunk(meeting_id: str, sequence: int, data: bytes) -> store.ChunkResult:
    """
    Store a chunk, feed live transcription, and redo a finished final pass with late audio

    Args:
        meeting_id (str): meeting id
        sequence (int): chunk number
        data (bytes): PCM data
    Returns:
        store.ChunkResult: outcome
    """
    result = store.receive_chunk(meeting_id, sequence, data)
    meeting = store.get_meeting(meeting_id)
    if result.duplicate:
        return result
    if meeting.status == store.STATUS_RECORDING:
        LiveTranscriber.audio_added(meeting_id, meeting.audio_bytes)
    elif meeting.status in RESTART_STATUSES:
        MeetingManager.request_pass(meeting_id)
    return result


@router.put("/{meeting_id}/chunks/{sequence}")
async def put_chunk(meeting_id: str, sequence: int, request: Request) -> store.ChunkResult:
    """
    Receive 2 s of 16 kHz mono 16-bit PCM; resending a chunk is harmless

    Args:
        meeting_id (str): meeting id
        sequence (int): chunk number, from 0
        request (Request): raw body
    Returns:
        store.ChunkResult: whether it was new and the next expected chunk
    Raises:
        HTTPException: 400 for a bad chunk, 404 when the meeting is gone
    """
    data = await request.body()
    try:
        return await run_in_threadpool(accept_chunk, meeting_id, sequence, data)
    except store.MeetingStateError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except store.MeetingNotFoundError as error:
        raise not_found(error) from error


@router.post("/{meeting_id}/stop")
def stop_meeting(meeting_id: str) -> store.MeetingView:
    """
    End a recording and queue its final pass

    Args:
        meeting_id (str): meeting id
    Returns:
        store.MeetingView: meeting
    Raises:
        HTTPException: 404 when missing
    """
    try:
        store.flush_pending(meeting_id)
        LiveTranscriber.stop(meeting_id)
        MeetingManager.request_pass(meeting_id)
    except store.MeetingNotFoundError as error:
        raise not_found(error) from error
    return full_view(meeting_id)


@router.post("/{meeting_id}/resume")
def resume_meeting(meeting_id: str) -> store.MeetingView:
    """
    Continue an interrupted recording (waiting chunks are appended first)

    Args:
        meeting_id (str): meeting id
    Returns:
        store.MeetingView: meeting, next_chunk tells where to continue
    Raises:
        HTTPException: 400 for an uploaded meeting, 404 when missing
    """
    try:
        if store.get_meeting(meeting_id).source != store.SOURCE_LIVE:
            raise HTTPException(status_code=400, detail="Only live meetings can be resumed.")
        store.flush_pending(meeting_id)
        store.set_status(meeting_id, store.STATUS_RECORDING)
    except store.MeetingNotFoundError as error:
        raise not_found(error) from error
    return full_view(meeting_id)


class ProcessBody(BaseModel):
    """Steps to run again (empty: everything)."""

    steps: List[str] = []


@router.post("/{meeting_id}/process")
def process_meeting(meeting_id: str, body: Optional[ProcessBody] = None) -> store.MeetingView:
    """
    Run steps again: "transcription", "speakers", "notes" or "notes:<kind>" (none: everything)

    Args:
        meeting_id (str): meeting id
        body (Optional[ProcessBody]): steps
    Returns:
        store.MeetingView: meeting
    Raises:
        HTTPException: 400 for bad steps, 409 when a run is already queued, 404 when missing
    """
    try:
        store.get_meeting(meeting_id)
        plan = plan_steps(body.steps if body else None, selected_note_keys())
    except store.MeetingNotFoundError as error:
        raise not_found(error) from error
    except StepsError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    if not run_plan(meeting_id, plan):
        raise HTTPException(status_code=409, detail="This meeting is already being processed.")
    return full_view(meeting_id)


def selected_note_keys() -> List[str]:
    """
    Get the note kinds picked in Settings

    Returns:
        List[str]: kinds
    """
    return [kind.key for kind in selected_kinds(get_setting("meeting_notes_outputs"))]


def run_plan(meeting_id: str, plan: StepPlan) -> bool:
    """
    Queue a plan: final pass (notes after it), or notes only

    Args:
        meeting_id (str): meeting id
        plan (StepPlan): plan
    Returns:
        bool: False when a run of that kind is already queued
    """
    if plan.mode is None:
        return MeetingNotesManager.request(meeting_id, plan.notes)
    store.flush_pending(meeting_id)
    LiveTranscriber.stop(meeting_id)
    return MeetingManager.request_pass(meeting_id, plan.mode, plan.notes)


@router.delete("/{meeting_id}")
def delete_meeting(meeting_id: str) -> Dict[str, str]:
    """
    Delete a meeting, its audio and its jobs (library copies stay)

    Args:
        meeting_id (str): meeting id
    Returns:
        Dict[str, str]: message
    Raises:
        HTTPException: 404 when missing
    """
    LiveTranscriber.forget(meeting_id)
    try:
        store.delete(meeting_id)
    except store.MeetingNotFoundError as error:
        raise not_found(error) from error
    MeetingManager.delete(meeting_id)
    MeetingNotesManager.delete(meeting_id)
    return {"message": "Meeting deleted."}


@router.post("/{meeting_id}/save")
def save_meeting(meeting_id: str, body: SaveBody) -> Dict[str, List[str]]:
    """
    Save the audio and the Markdown transcript to the library

    Args:
        meeting_id (str): meeting id
        body (SaveBody): title, date, folder, projects, tags
    Returns:
        Dict[str, List[str]]: {files}
    Raises:
        HTTPException: 400 for a bad request, 404 when missing
    """
    request = library.SaveRequest(body.title.strip() or "Meeting", body.date, body.folder, body.projects, body.tags)
    try:
        paths = library.save(meeting_id, request, after_audio_saved, after_text_saved)
    except (ValueError, FileExistsError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except store.MeetingNotFoundError as error:
        raise not_found(error) from error
    return {"files": paths}


@router.post("/{meeting_id}/pdf")
def meeting_pdf(meeting_id: str, body: PdfBody) -> Response:
    """
    Download the PDF of a meeting with the parts chosen

    Args:
        meeting_id (str): meeting id
        body (PdfBody): parts wanted
    Returns:
        Response: PDF attachment
    Raises:
        HTTPException: 404 when missing
    """
    try:
        name, document = pdf.meeting_pdf(meeting_id, body.options())
    except store.MeetingNotFoundError as error:
        raise not_found(error) from error
    disposition = f"attachment; filename*=UTF-8''{quote(name)}"
    return Response(document, media_type=PDF_MEDIA_TYPE, headers={"Content-Disposition": disposition})


@router.post("/{meeting_id}/pdf/save")
def save_meeting_pdf(meeting_id: str, body: PdfSaveBody) -> Dict[str, str]:
    """
    Write the PDF of a meeting to the library

    Args:
        meeting_id (str): meeting id
        body (PdfSaveBody): parts wanted, day and folder
    Returns:
        Dict[str, str]: {path}
    Raises:
        HTTPException: 400 for a bad folder, 404 when missing
    """
    try:
        path = pdf.save_pdf(meeting_id, body.options(), body.folder, body.date)
    except (ValueError, FileExistsError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except store.MeetingNotFoundError as error:
        raise not_found(error) from error
    after_text_saved(str(path))
    return {"path": str(path)}


def after_audio_saved(path: str) -> None:
    """
    Register saved audio: recent files and preview (its transcription is already stored)

    Args:
        path (str): library path
    Returns:
        None
    """
    add_recent_added_file(path)
    if get_setting("enable_auto_preview") and not PreviewManager.has_open_task(path):
        PreviewManager.add_file_to_queue(path)


def after_text_saved(path: str) -> None:
    """
    Register a saved transcript: recent files and the usual jobs (summary, preview)

    Args:
        path (str): library path
    Returns:
        None
    """
    add_recent_added_file(path)
    queue_new_file_jobs(path)


# MARK: Audio


def parse_range(header: Optional[str], size: int) -> Optional[Tuple[int, int]]:
    """
    Read a single byte range header

    Args:
        header (Optional[str]): Range header
        size (int): file size
    Returns:
        Optional[Tuple[int, int]]: inclusive (first, last), None for the whole file
    Raises:
        HTTPException: 416 for a range outside the file
    """
    match = RANGE_HEADER.match(header or "")
    if match is None or match.groups() == ("", ""):
        return None
    first_text, last_text = match.groups()
    if first_text:
        first, last = int(first_text), int(last_text) if last_text else size - 1
    else:
        first, last = max(size - int(last_text), 0), size - 1
    if first >= size or first > last:
        raise HTTPException(status_code=HTTP_RANGE_NOT_SATISFIABLE, detail="Range outside the file.")
    return first, min(last, size - 1)


def read_blocks(path: Path, first: int, length: int) -> Iterator[bytes]:
    """
    Stream part of a file

    Args:
        path (Path): file
        first (int): first byte
        length (int): bytes to send
    Returns:
        Iterator[bytes]: blocks
    """
    with path.open("rb") as file:
        file.seek(first)
        remaining = length
        while remaining > 0:
            block = file.read(min(STREAM_BLOCK_BYTES, remaining))
            if not block:
                return
            remaining -= len(block)
            yield block


@router.get("/{meeting_id}/peaks")
def meeting_peaks(meeting_id: str) -> Dict[str, object]:
    """
    Get the waveform of a meeting (timeline view)

    Args:
        meeting_id (str): meeting id
    Returns:
        Dict[str, object]: {per_second, peaks}
    Raises:
        HTTPException: 404 when the meeting or its audio is missing, 422 when undecodable
    """
    try:
        meeting = store.get_meeting(meeting_id)
    except store.MeetingNotFoundError as error:
        raise not_found(error) from error
    path = store.audio_path(meeting)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="No audio yet.")
    try:
        values = peaks.cached_peaks(path, store.folder_of(meeting_id))
    except (OSError, ValueError) as error:
        raise HTTPException(status_code=422, detail=f"Cannot read the audio: {error}") from error
    return {"per_second": peaks.PEAKS_PER_SECOND, "peaks": values}


@router.get("/{meeting_id}/audio")
def meeting_audio(meeting_id: str, range_header: Optional[str] = Header(None, alias="range")) -> Response:
    """
    Stream the meeting audio with byte ranges (seeking in the player)

    Args:
        meeting_id (str): meeting id
        range_header (Optional[str]): Range header
    Returns:
        Response: audio, 206 for a range
    Raises:
        HTTPException: 404 when the meeting or its audio is missing
    """
    try:
        meeting = store.get_meeting(meeting_id)
    except store.MeetingNotFoundError as error:
        raise not_found(error) from error
    path = store.audio_path(meeting)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="No audio yet.")
    size = path.stat().st_size
    media_type = LIVE_MEDIA_TYPE if meeting.source == store.SOURCE_LIVE else guess_mime(path.name)
    span = parse_range(range_header, size)
    headers = {"Accept-Ranges": "bytes"}
    if span is None:
        headers["Content-Length"] = str(size)
        return StreamingResponse(read_blocks(path, 0, size), media_type=media_type or FALLBACK_MEDIA_TYPE, headers=headers)
    first, last = span
    headers.update({"Content-Range": f"bytes {first}-{last}/{size}", "Content-Length": str(last - first + 1)})
    return StreamingResponse(
        read_blocks(path, first, last - first + 1),
        status_code=HTTP_PARTIAL_CONTENT,
        media_type=media_type or FALLBACK_MEDIA_TYPE,
        headers=headers,
    )
