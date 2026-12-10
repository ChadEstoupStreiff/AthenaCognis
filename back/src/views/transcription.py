import logging
import os
import traceback
from dataclasses import asdict
from typing import Dict, List, Optional

from controllers.JobManager import JobAlreadyQueuedError, JobTaskInfo
from controllers.meetings import store as meeting_store
from controllers.MeetingManager import MeetingManager
from controllers.TranscriptionManager import TranscriptionManager
from fastapi import APIRouter, HTTPException

# Kind of a meeting task in the merged list (`file` = meeting id, `label` = title).
MEETING_KIND = "meeting"
DELETED_MEETING = "(deleted meeting)"
TaskRow = Dict[str, Optional[str]]

router = APIRouter(prefix="/transcription", tags=["Transcription"])


@router.get("/health")
async def health() -> str:
    """
    Get the health of the transcription and meeting (diarization) daemons

    Returns:
        str: RUNNING when both daemon threads are alive, DEAD otherwise
    """
    alive = TranscriptionManager.is_alive() and MeetingManager.is_alive()
    return "RUNNING" if alive else "DEAD"


def meeting_label(title: str) -> str:
    """
    Label a meeting task in the transcription panel

    Args:
        title (str): meeting title
    Returns:
        str: label
    """
    return f"Meeting: {title}"


def running_item() -> Optional[str]:
    """
    Get what is being transcribed: a file path, or a meeting label

    Returns:
        Optional[str]: running item, None when idle
    """
    if TranscriptionManager.in_progress_file:
        return TranscriptionManager.in_progress_file
    meeting_id = MeetingManager.in_progress_file
    if meeting_id is None:
        return None
    return meeting_label(meeting_store.titles_of([meeting_id]).get(meeting_id, DELETED_MEETING))


def merged_tasks(files: List[JobTaskInfo], meetings: List[JobTaskInfo]) -> List[TaskRow]:
    """
    Merge file transcriptions and meeting passes, newest first; meeting rows carry a label

    Args:
        files (List[JobTaskInfo]): transcription runs
        meetings (List[JobTaskInfo]): meeting final passes
    Returns:
        List[TaskRow]: tasks
    """
    titles = meeting_store.titles_of({task.file for task in meetings})
    rows: List[TaskRow] = [asdict(task) for task in files]
    rows.extend(
        {
            **asdict(task),
            "label": meeting_label(titles.get(task.file, DELETED_MEETING)),
            "kind": MEETING_KIND,
        }
        for task in meetings
    )
    return sorted(rows, key=lambda row: row["added"] or "", reverse=True)


@router.get("/running")
async def get_running_transcription():
    """
    Get the list of currently running transcription tasks.
    """
    try:
        return running_item()
    except Exception as e:
        logging.error(f"Error retrieving running transcription tasks: {str(e)}")
        logging.error(traceback.format_exc())
        raise HTTPException(
            status_code=500,
            detail=f"Error retrieving running transcription tasks: {str(e)}",
        )


@router.get("/get/{file:path}")
async def get_transcription_status(file: str):
    """
    Get the status of the transcription processing.
    """
    try:
        return TranscriptionManager.get(file)
    except Exception as e:
        logging.error(f"Error retrieving transcription status for {file}: {str(e)}")
        logging.error(traceback.format_exc())
        raise HTTPException(
            status_code=500,
            detail=f"Error retrieving transcription status for {file}: {str(e)}",
        )


@router.get("/tasks/{file:path}")
async def get_transcription_task(file: str):
    """
    Get the transcription task details for a specific file.
    """
    try:
        return TranscriptionManager.get_tasks(file)
    except Exception as e:
        logging.error(f"Error retrieving transcription task for {file}: {str(e)}")
        logging.error(traceback.format_exc())
        raise HTTPException(
            status_code=500,
            detail=f"Error retrieving transcription task for {file}: {str(e)}",
        )


@router.get("/tasks")
async def list_transcription_tasks():
    """
    List all transcription tasks.
    """
    try:
        return merged_tasks(TranscriptionManager.list_tasks(), MeetingManager.list_tasks())
    except Exception as e:
        logging.error(f"Error listing transcription tasks: {str(e)}")
        logging.error(traceback.format_exc())
        raise HTTPException(
            status_code=500, detail=f"Error listing transcription tasks: {str(e)}"
        )


@router.post("/ask/{file:path}")
async def launch_transcription(file: str):
    """
    Launch transcription processing for a specific file.
    """
    if not os.path.exists(file):
        raise HTTPException(status_code=404, detail=f"File {file} does not exist.")

    try:
        TranscriptionManager.add_file_to_queue(file)
        return {"message": f"Transcription launched for {file}."}
    except JobAlreadyQueuedError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except Exception as e:
        logging.error(f"Error launching transcription for {file}: {str(e)}")
        logging.error(traceback.format_exc())
        raise HTTPException(
            status_code=500,
            detail=f"Error launching transcription for {file}: {str(e)}",
        )
