"""Steps of a meeting that can be run again: transcription, speakers, notes (all or some)."""

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Dict, List, Optional, Sequence, Type

from sqlalchemy.orm import Session

from controllers.meetings.notes import NOTE_KINDS
from db import JobTask, TaskStateEnum

STEP_TRANSCRIPTION = "transcription"
STEP_SPEAKERS = "speakers"
STEP_NOTES = "notes"
# Guess the names of the unnamed speakers (also run after every notes run).
STEP_NAMES = "names"
NOTE_STEP_PREFIX = "notes:"
MODE_FULL = "full"
MODE_SPEAKERS = "speakers"
KNOWN_KINDS = tuple(kind.key for kind in NOTE_KINDS)


class StepsError(ValueError):
    """Raised when a step request names nothing to run or an unknown step."""


@dataclass(frozen=True)
class StepPlan:
    """What a "process again" request runs."""

    # Final pass mode, None to skip it.
    mode: Optional[str]
    # Note kinds after it (None: kinds of Settings, automatic rule; []: no notes).
    notes: Optional[List[str]]


def note_kinds_of(steps: Sequence[str], selected: Sequence[str]) -> List[str]:
    """
    Read the note kinds asked by steps ("notes" = the kinds picked in Settings)

    Args:
        steps (Sequence[str]): requested steps
        selected (Sequence[str]): kinds picked in Settings
    Returns:
        List[str]: kinds in tab order
    Raises:
        StepsError: when a note kind is unknown
    """
    wanted = {step[len(NOTE_STEP_PREFIX) :] for step in steps if step.startswith(NOTE_STEP_PREFIX)}
    unknown = wanted - set(KNOWN_KINDS)
    if unknown:
        raise StepsError(f"Unknown note: {', '.join(sorted(unknown))}")
    if STEP_NOTES in steps:
        wanted |= set(selected)
    return [kind for kind in KNOWN_KINDS if kind in wanted]


def plan_steps(steps: Optional[Sequence[str]], selected: Sequence[str]) -> StepPlan:
    """
    Turn requested steps into a plan; no steps = everything, like a new meeting (speaker names
    are guessed after every notes run, so "names" alone is an empty notes run)

    Args:
        steps (Optional[Sequence[str]]): requested steps
        selected (Sequence[str]): note kinds picked in Settings
    Returns:
        StepPlan: plan
    Raises:
        StepsError: when nothing would run or a step is unknown
    """
    if not steps:
        return StepPlan(MODE_FULL, None)
    known = {STEP_TRANSCRIPTION, STEP_SPEAKERS, STEP_NOTES, STEP_NAMES}
    unknown = [step for step in steps if step not in known and not step.startswith(NOTE_STEP_PREFIX)]
    if unknown:
        raise StepsError(f"Unknown step: {', '.join(unknown)}")
    mode = MODE_FULL if STEP_TRANSCRIPTION in steps else MODE_SPEAKERS if STEP_SPEAKERS in steps else None
    notes = note_kinds_of(steps, selected)
    if mode is None and not notes and STEP_NAMES not in steps:
        raise StepsError("Pick at least one step to run.")
    return StepPlan(mode, notes)


def running_params(db: Session, model: Type[JobTask], file: str) -> Dict[str, object]:
    """
    Read the parameters stored on the running task of a file

    Args:
        db (Session): session
        model (Type[JobTask]): task table with a `params` column
        file (str): meeting id
    Returns:
        Dict[str, object]: parameters, empty when none
    """
    task = (
        db.query(model)
        .filter(model.file == file, model.state == TaskStateEnum.IN_PROGRESS)
        .order_by(model.added.desc())
        .first()
    )
    raw = getattr(task, "params", None)
    try:
        data = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def new_task_with_params(model: Type[JobTask], file: str, payload: Optional[str]) -> JobTask:
    """
    Create a pending task keeping its parameters

    Args:
        model (Type[JobTask]): task table with a `params` column
        file (str): meeting id
        payload (Optional[str]): JSON parameters
    Returns:
        JobTask: pending task
    """
    return model(file=file, added=datetime.now(), state=TaskStateEnum.PENDING, params=payload)
