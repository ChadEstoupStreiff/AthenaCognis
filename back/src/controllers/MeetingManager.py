"""Final pass of meetings: full transcription and pyannote diarization, as a background job."""

import json
import logging
from dataclasses import replace
from datetime import datetime
from typing import List, Optional

from sqlalchemy.orm import Session

from controllers.JobManager import JobAlreadyQueuedError, JobManager
from controllers.MeetingNotesManager import MeetingNotesManager
from controllers.meetings import speaker_contacts, store
from controllers.meetings.final_pass import (
    SPEAKERS_ONLY,
    FinalResult,
    config_from,
    run_final_pass,
)
from controllers.meetings.steps import (
    MODE_FULL,
    MODE_SPEAKERS,
    new_task_with_params,
    running_params,
)
from controllers.meetings.transcript import Segment, reassign_speakers, to_plain_text
from db import JobTask, Meeting, MeetingTask, Transcription
from views.settings import get_setting

logger = logging.getLogger(__name__)


def store_library_transcription(db: Session, file: str, segments: List[Segment]) -> None:
    """
    Give a library file the transcript of its meeting (speakers and timestamps)

    Args:
        db (Session): job session, committed with the task
        file (str): library path
        segments (List[Segment]): final lines
    Returns:
        None
    """
    db.query(Transcription).filter(Transcription.file == file).delete()
    db.add(Transcription(file=file, date=datetime.now(), transcription=to_plain_text(segments)))


def final_segments(meeting: Meeting, result: FinalResult, mode: str) -> List[Segment]:
    """
    Get the new lines of a meeting: the new transcript, or the old one with new speakers

    Args:
        meeting (Meeting): meeting row
        result (FinalResult): script output
        mode (str): MODE_FULL or MODE_SPEAKERS
    Returns:
        List[Segment]: lines
    Raises:
        ValueError: when speakers are detected again on a meeting without transcript
    """
    if mode == MODE_FULL:
        return result.segments
    lines = store.load_segments(meeting.segments) or store.load_segments(meeting.live_segments)
    if not lines:
        raise ValueError("No transcript to give speakers to: run the transcription first.")
    return reassign_speakers(lines, result.turns)


def queue_notes(meeting_id: str, notes: object) -> None:
    """
    Queue the notes that follow a pass

    Args:
        meeting_id (str): meeting id
        notes (object): None for the automatic rule, else the list of kinds to write
    Returns:
        None
    """
    if notes is None:
        MeetingNotesManager.after_final_pass(meeting_id)
    elif isinstance(notes, list):
        MeetingNotesManager.request(meeting_id, [str(kind) for kind in notes])


class MeetingManager(JobManager):
    """Re-transcribe a whole meeting and find its speakers (or only its speakers); file = meeting id."""

    name = "MEETING"
    task_model = MeetingTask

    @classmethod
    def new_task(cls, file: str, payload: Optional[str]) -> JobTask:
        """
        Create a pending pass keeping its mode and the notes that follow it

        Args:
            file (str): meeting id
            payload (Optional[str]): JSON {"mode", "notes"}
        Returns:
            JobTask: pending task
        """
        return new_task_with_params(MeetingTask, file, payload)

    @classmethod
    def run_pass(cls, meeting: Meeting, mode: str) -> FinalResult:
        """
        Run the final pass script, marking the meeting failed when it fails

        Args:
            meeting (Meeting): meeting row
            mode (str): MODE_FULL or MODE_SPEAKERS (no transcription)
        Returns:
            FinalResult: script output
        Raises:
            RuntimeError: when the script fails
        """
        config = config_from(get_setting, "meeting")
        if mode == MODE_SPEAKERS:
            config = replace(config, whisper=SPEAKERS_ONLY)
        progress = store.progress_path(meeting.id)
        progress.parent.mkdir(parents=True, exist_ok=True)
        try:
            return run_final_pass(store.audio_path(meeting), config, progress)
        except (RuntimeError, ValueError, TypeError, OSError) as error:
            store.set_status(meeting.id, store.STATUS_FAILED, str(error))
            raise RuntimeError(str(error)) from error
        finally:
            progress.unlink(missing_ok=True)

    @classmethod
    def process(cls, file: str, db: Session) -> str:
        """
        Run the final pass of a meeting, store its transcript, then queue its notes

        Args:
            file (str): meeting id
            db (Session): job session (the meeting row is written in its own session)
        Returns:
            str: short report stored as the task result
        Raises:
            RuntimeError: when the final pass fails (the meeting is marked failed)
        """
        params = running_params(db, MeetingTask, file)
        mode = MODE_SPEAKERS if params.get("mode") == MODE_SPEAKERS else MODE_FULL
        meeting = store.get_meeting(file)
        result = cls.run_pass(meeting, mode)
        try:
            segments = final_segments(meeting, result, mode)
        except ValueError as error:
            store.set_status(file, store.STATUS_FAILED, str(error))
            raise RuntimeError(str(error)) from error
        language = result.language or meeting.language
        store.store_result(file, segments, language, max(result.duration, meeting.duration), result.voices)
        speaker_contacts.link_by_voice(file)
        if meeting.library_file:
            store_library_transcription(db, meeting.library_file, segments)
        queue_notes(file, params.get("notes"))
        speakers = {segment.speaker for segment in segments if segment.speaker}
        report = f"{len(segments)} lines, {len(speakers)} speakers"
        return "; ".join([report, *result.warnings])

    @classmethod
    def request_pass(
        cls, meeting_id: str, mode: str = MODE_FULL, notes: Optional[List[str]] = None
    ) -> bool:
        """
        Mark a meeting as processing and queue its final pass

        Args:
            meeting_id (str): meeting id
            mode (str): MODE_FULL, or MODE_SPEAKERS to detect speakers again only
            notes (Optional[List[str]]): notes to write after (None: automatic rule, []: none)
        Returns:
            bool: False when a pass was already queued or running
        """
        store.set_status(meeting_id, store.STATUS_PROCESSING)
        try:
            cls.add_file_to_queue(meeting_id, json.dumps({"mode": mode, "notes": notes}))
        except JobAlreadyQueuedError:
            return False
        return True
