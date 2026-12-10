"""AI notes of a meeting: summary, minutes, per-speaker notes, to-dos, decisions, open questions."""

from dataclasses import dataclass
from typing import Callable, List, Mapping, Sequence, Tuple

from controllers.meetings import store
from controllers.meetings.progress import ProgressFile
from controllers.meetings.transcript import Segment, format_timestamp, to_plain_text
from db import Meeting
from tools.prompts import render

PROMPT_PREFIX = "meeting."
DATE_FORMAT = "%Y-%m-%d %H:%M"
# Summary length: a base, plus some words per minute of meeting, capped.
SUMMARY_BASE_WORDS = 200
SUMMARY_WORDS_PER_MINUTE = 20
SUMMARY_MAX_WORDS = 1500
SUMMARY_WORDS_ROUNDING = 50
SECONDS_PER_MINUTE = 60

Ask = Callable[[str], str]


@dataclass(frozen=True)
class NoteKind:
    """One AI text written from a meeting."""

    key: str
    label: str


# Every kind, in tab order; the setting "meeting_notes_outputs" picks some.
NOTE_KINDS: Tuple[NoteKind, ...] = (
    NoteKind("summary", "Summary"),
    NoteKind("notes", "Notes"),
    NoteKind("speakers", "Per speaker"),
    NoteKind("todos", "To-dos"),
    NoteKind("decisions", "Decisions"),
    NoteKind("questions", "Open questions"),
)


def selected_kinds(setting: object) -> List[NoteKind]:
    """
    Keep the known kinds of a setting, in tab order

    Args:
        setting (object): "meeting_notes_outputs" value
    Returns:
        List[NoteKind]: kinds to write
    """
    wanted = set(setting) if isinstance(setting, list) else set()
    return [kind for kind in NOTE_KINDS if kind.key in wanted]


def sections_of(notes: Mapping[str, str]) -> List[Tuple[str, str]]:
    """
    Order stored notes for a document: (label, markdown) in tab order

    Args:
        notes (Mapping[str, str]): {kind: markdown}
    Returns:
        List[Tuple[str, str]]: sections
    """
    return [(kind.label, notes[kind.key]) for kind in NOTE_KINDS if notes.get(kind.key)]


def summary_words(seconds: float) -> int:
    """
    Choose the summary length of a meeting: longer meetings get longer summaries

    Args:
        seconds (float): meeting length
    Returns:
        int: target words, rounded to 50
    """
    words = SUMMARY_BASE_WORDS + SUMMARY_WORDS_PER_MINUTE * seconds / SECONDS_PER_MINUTE
    rounded = round(words / SUMMARY_WORDS_ROUNDING) * SUMMARY_WORDS_ROUNDING
    return int(min(SUMMARY_MAX_WORDS, rounded))


def prompt_for(kind: NoteKind, meeting: Meeting, transcript: str, seconds: float) -> str:
    """
    Fill the prompt of one note kind

    Args:
        kind (NoteKind): note kind
        meeting (Meeting): meeting row
        transcript (str): "[HH:MM:SS] Name: text" lines
        seconds (float): meeting length
    Returns:
        str: prompt
    """
    return render(
        f"{PROMPT_PREFIX}{kind.key}",
        title=meeting.title,
        date=meeting.created.strftime(DATE_FORMAT),
        duration=format_timestamp(seconds),
        words=summary_words(seconds),
        transcript=transcript,
    )


def segments_of(meeting: Meeting) -> List[Segment]:
    """
    Get the transcript lines of a meeting: final, else live

    Args:
        meeting (Meeting): meeting row
    Returns:
        List[Segment]: lines
    Raises:
        ValueError: when the meeting has no transcript
    """
    segments = store.load_segments(meeting.segments) or store.load_segments(meeting.live_segments)
    if not segments:
        raise ValueError("This meeting has no transcript yet.")
    return segments


def write_notes(
    meeting_id: str, kinds: Sequence[NoteKind], ask: Ask, progress: ProgressFile, keep_others: bool
) -> int:
    """
    Write each note kind with the AI and store it as soon as it is ready

    Args:
        meeting_id (str): meeting id
        kinds (Sequence[NoteKind]): kinds to write, in order
        ask (Ask): prompt → answer of the routed model
        progress (ProgressFile): progress shown on the meeting page
        keep_others (bool): keep the notes of other kinds (rewrite of some notes only)
    Returns:
        int: notes written
    Raises:
        ValueError: when the meeting has no transcript
    """
    meeting = store.get_meeting(meeting_id)
    segments = segments_of(meeting)
    transcript = to_plain_text(segments, store.load_names(meeting.speakers))
    seconds = max(meeting.duration, segments[-1].end)
    if not keep_others:
        store.clear_notes(meeting_id)
    for kind in kinds:
        progress.start(kind.label)
        answer = ask(prompt_for(kind, meeting, transcript, seconds)).strip()
        store.save_note(meeting_id, kind.key, answer)
    return len(kinds)
