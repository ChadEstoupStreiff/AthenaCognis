"""AI notes of meetings (summary, notes, to-dos...) as a background job; file = meeting id."""

import json
import logging
from typing import List, Optional

from sqlalchemy.orm import Session

from controllers.JobManager import JobAlreadyQueuedError, JobManager
from controllers.meetings import store
from controllers.meetings.notes import NAMES_STAGE, name_speakers, selected_kinds, write_notes
from controllers.meetings.progress import ProgressFile
from controllers.meetings.steps import new_task_with_params, running_params
from db import JobTask, MeetingNotesTask
from tools.ai import request_llm
from views.settings import get_setting

logger = logging.getLogger(__name__)

SETTING_PREFIX = "meeting_notes"
FALLBACK_SETTING_PREFIX = "summarization"
OUTPUTS_SETTING = "meeting_notes_outputs"
AUTO_SETTING = "meeting_notes_auto"


def routing_prefix() -> str:
    """
    Settings prefix of note requests (Summaries routing until Meeting notes is set)

    Returns:
        str: "meeting_notes" when meeting_notes_type is set, "summarization" otherwise
    """
    return SETTING_PREFIX if get_setting(f"{SETTING_PREFIX}_type") else FALLBACK_SETTING_PREFIX


def ask_notes_llm(prompt: str) -> str:
    """
    Send a prompt to the model routed for meeting notes

    Args:
        prompt (str): prompt
    Returns:
        str: answer
    """
    _, _, answer = request_llm(setting_prefix=routing_prefix(), prompt=prompt)
    return str(answer)


class MeetingNotesManager(JobManager):
    """Write the AI notes picked in Settings › Meetings, one request per note."""

    name = "MEETING_NOTES"
    task_model = MeetingNotesTask

    @classmethod
    def process(cls, file: str, db: Session) -> str:
        """
        Write the notes of a meeting, then guess the names of its unnamed speakers

        Args:
            file (str): meeting id
            db (Session): job session (notes are stored in their own sessions)
        Returns:
            str: short report stored as the task result
        Raises:
            ValueError: when the meeting has no transcript
        """
        asked = running_params(db, MeetingNotesTask, file).get("kinds")
        kinds = selected_kinds(asked if asked is not None else get_setting(OUTPUTS_SETTING))
        path = store.notes_progress_path(file)
        path.parent.mkdir(parents=True, exist_ok=True)
        progress = ProgressFile(path, plan=[*(kind.label for kind in kinds), NAMES_STAGE])
        try:
            written = write_notes(file, kinds, ask_notes_llm, progress, asked is not None) if kinds else 0
            named = name_speakers(file, ask_notes_llm, progress)
        finally:
            path.unlink(missing_ok=True)
        return f"{written} notes written, {named} speaker names guessed"

    @classmethod
    def new_task(cls, file: str, payload: Optional[str]) -> JobTask:
        """
        Create a pending notes run keeping the kinds asked

        Args:
            file (str): meeting id
            payload (Optional[str]): JSON {"kinds"}, None for the kinds of Settings
        Returns:
            JobTask: pending task
        """
        return new_task_with_params(MeetingNotesTask, file, payload)

    @classmethod
    def request(cls, meeting_id: str, kinds: Optional[List[str]] = None) -> bool:
        """
        Queue the notes of a meeting (then the speaker names)

        Args:
            meeting_id (str): meeting id
            kinds (Optional[List[str]]): notes to rewrite (others kept, [] for names only), None for
                all of Settings
        Returns:
            bool: False when notes are already queued or being written
        """
        payload = None if kinds is None else json.dumps({"kinds": kinds})
        try:
            cls.add_file_to_queue(meeting_id, payload)
        except JobAlreadyQueuedError:
            return False
        return True

    @classmethod
    def after_final_pass(cls, meeting_id: str) -> None:
        """
        Queue the notes after a final pass when automatic notes are on, else the speaker names only

        Args:
            meeting_id (str): meeting id
        Returns:
            None
        """
        automatic = get_setting(AUTO_SETTING) is not False
        cls.request(meeting_id, None if automatic else [])
