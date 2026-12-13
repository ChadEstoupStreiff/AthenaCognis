"""Meetings tools: find recorded meetings, read their AI notes and their transcript."""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Dict, List, Optional, Sequence, Tuple

from controllers.assistant.calendar_tools import parse_day
from controllers.assistant.read_tools import bounded
from controllers.assistant.registry import (
    START_PARAM,
    Tool,
    ToolArgs,
    ToolError,
    ToolParam,
    always_taints,
    paged_text,
)
from controllers.assistant.scratch_tools import (
    TEMP_FILE_DAYS,
    USAGE_HINT,
    new_temp_path,
)
from controllers.meetings import pdf, store
from controllers.meetings.notes import NOTE_KINDS, sections_of
from controllers.meetings.tagged import tagged_media
from controllers.meetings.transcript import (
    Segment,
    format_timestamp,
    merge_runs,
    speaker_name,
)
from db import get_db
from db.models import Meeting
from views.settings import get_setting

DEFAULT_MEETING_LIMIT = 10
MAX_MEETING_LIMIT = 30
MATCHES_PER_MEETING = 3
MATCH_CHARS = 300
SUMMARY_PREVIEW_CHARS = 400
TAG_SETTING = "meeting_tag"
TIME_SEPARATOR = ":"
SECONDS_PER_UNIT = 60
MAX_TIME_PARTS = 3
NOTE_KEYS = tuple(kind.key for kind in NOTE_KINDS)
LIVE_NOTE = "\n(Live transcript: speakers are approximate until the meeting is processed.)"
NO_TRANSCRIPT = "[No transcript yet]"

JsonRow = dict[str, object]


@dataclass(frozen=True)
class Line:
    """One speaker turn of a transcript, as searched and quoted."""

    start: float
    speaker: str
    text: str


def visible_meetings(first: Optional[date], last: Optional[date]) -> List[Meeting]:
    """
    Load the meetings shown on the Meetings page, newest first, optionally within some days

    Args:
        first (Optional[date]): first day included
        last (Optional[date]): last day included
    Returns:
        List[Meeting]: detached rows (library ones only while their file carries the linked tag)
    """
    tag = get_setting(TAG_SETTING)
    tagged = set(tagged_media(tag if isinstance(tag, str) else ""))
    with get_db() as db:
        query = db.query(Meeting)
        if first is not None:
            query = query.filter(Meeting.created >= datetime.combine(first, time.min))
        if last is not None:
            query = query.filter(Meeting.created < datetime.combine(last + timedelta(days=1), time.min))
        rows = [row for row in query.order_by(Meeting.created.desc()) if row.library_file is None or row.library_file in tagged]
        for row in rows:
            db.expunge(row)
        return rows


def transcript_of(meeting: Meeting) -> Tuple[List[Segment], str]:
    """
    Get the best transcript of a meeting and where it comes from

    Args:
        meeting (Meeting): meeting row
    Returns:
        Tuple[List[Segment], str]: lines, and "final" (accurate speakers), "live" (approximate) or "none"
    """
    final = store.load_segments(meeting.segments)
    if final:
        return final, "final"
    live = store.load_segments(meeting.live_segments)
    return live, "live" if live else "none"


def lines_of(segments: Sequence[Segment], names: Dict[str, str]) -> List[Line]:
    """
    Merge a transcript into speaker turns with display names

    Args:
        segments (Sequence[Segment]): transcript lines
        names (Dict[str, str]): speaker names given by the user
    Returns:
        List[Line]: turns
    """
    with_speakers = any(segment.speaker for segment in segments)
    return [
        Line(start, speaker_name(speaker, names) if with_speakers else "", " ".join(texts))
        for speaker, start, texts in merge_runs(segments)
    ]


def query_words(query: Optional[str]) -> List[str]:
    """
    Split a search into lowercase words

    Args:
        query (Optional[str]): search text
    Returns:
        List[str]: words (empty for no search)
    """
    return (query or "").lower().split()


def hit_count(text: str, words: Sequence[str]) -> int:
    """
    Count the search words found in a text

    Args:
        text (str): searched text
        words (Sequence[str]): lowercase words
    Returns:
        int: words found
    """
    lowered = text.lower()
    return sum(1 for word in words if word in lowered)


def best_matches(lines: Sequence[Line], words: Sequence[str]) -> List[JsonRow]:
    """
    Quote the turns that hold the most search words, in meeting order

    Args:
        lines (Sequence[Line]): speaker turns
        words (Sequence[str]): lowercase words
    Returns:
        List[JsonRow]: time, speaker and text of the best turns
    """
    scored = [(hit_count(line.text, words), line) for line in lines]
    best = sorted((pair for pair in scored if pair[0]), key=lambda pair: -pair[0])[:MATCHES_PER_MEETING]
    return [
        {"time": format_timestamp(line.start), "speaker": line.speaker, "text": line.text[:MATCH_CHARS]}
        for _, line in sorted(best, key=lambda pair: pair[1].start)
    ]


def meeting_row(meeting: Meeting, lines: Sequence[Line], source: str, words: Sequence[str]) -> JsonRow:
    """
    Describe a meeting found by a search

    Args:
        meeting (Meeting): meeting row
        lines (Sequence[Line]): its speaker turns
        source (str): transcript origin (final, live, none)
        words (Sequence[str]): lowercase search words
    Returns:
        JsonRow: id, title, date, duration, speakers, notes available, summary preview and matching quotes
    """
    notes = store.resolved_notes(meeting)
    row: JsonRow = {
        "id": meeting.id,
        "title": meeting.title,
        "date": meeting.created.isoformat(timespec="minutes"),
        "duration": format_timestamp(meeting.duration),
        "status": store.shown_status(meeting, datetime.now()),
        "transcript": source,
        "speakers": sorted({line.speaker for line in lines if line.speaker}),
        "notes": [key for key in NOTE_KEYS if notes.get(key)],
    }
    if notes.get("summary"):
        row["summary_preview"] = notes["summary"][:SUMMARY_PREVIEW_CHARS]
    if words:
        row["matches"] = best_matches(lines, words)
    return row


def matches_meeting(meeting: Meeting, lines: Sequence[Line], words: Sequence[str], speaker: Optional[str]) -> bool:
    """
    Tell whether a meeting answers a search: every word in its title, notes or transcript, and the speaker present

    Args:
        meeting (Meeting): meeting row
        lines (Sequence[Line]): its speaker turns
        words (Sequence[str]): lowercase search words
        speaker (Optional[str]): part of a speaker name
    Returns:
        bool: True when it matches
    """
    if speaker and not any(speaker.lower() in line.speaker.lower() for line in lines):
        return False
    haystack = " ".join(
        [meeting.title, *store.resolved_notes(meeting).values(), *(line.text for line in lines)]
    )
    return hit_count(haystack, words) == len(words)


@dataclass(frozen=True)
class Found:
    """Meeting answering a search, with its speaker turns."""

    meeting: Meeting
    lines: List[Line]
    source: str


@dataclass(frozen=True)
class MeetingQuery:
    """What a meeting search looks for."""

    words: List[str]
    speaker: Optional[str] = None
    first: Optional[date] = None
    last: Optional[date] = None


def find_meetings(query: MeetingQuery, limit: int) -> List[Found]:
    """
    Find the meetings answering a search, newest first

    Args:
        query (MeetingQuery): words, speaker and days
        limit (int): maximum meetings
    Returns:
        List[Found]: meetings with their turns and transcript origin
    """
    found: List[Found] = []
    for meeting in visible_meetings(query.first, query.last):
        segments, source = transcript_of(meeting)
        lines = lines_of(segments, store.speaker_names(meeting))
        if matches_meeting(meeting, lines, query.words, query.speaker):
            found.append(Found(meeting, lines, source))
        if len(found) >= limit:
            break
    return found


def search_meetings(args: ToolArgs) -> List[JsonRow]:
    """
    Find meetings by words said or written in their notes, by speaker or by date, newest first

    Args:
        args (ToolArgs): query, speaker, start_date, end_date, limit
    Returns:
        List[JsonRow]: meetings with quotes of the matching turns
    """
    query = MeetingQuery(
        words=query_words(args.text("query")),
        speaker=args.text("speaker"),
        first=parse_day(args.required_text("start_date"), "start_date") if args.has("start_date") else None,
        last=parse_day(args.required_text("end_date"), "end_date") if args.has("end_date") else None,
    )
    limit = bounded(args.integer("limit", DEFAULT_MEETING_LIMIT), MAX_MEETING_LIMIT)
    return [
        meeting_row(item.meeting, item.lines, item.source, query.words) for item in find_meetings(query, limit)
    ]


def find_meeting(meeting_id: str) -> Meeting:
    """
    Load a meeting given by the model

    Args:
        meeting_id (str): meeting id
    Returns:
        Meeting: detached row
    Raises:
        ToolError: when the id is unknown
    """
    try:
        return store.get_meeting(meeting_id)
    except store.MeetingNotFoundError as error:
        raise ToolError("No meeting with this id. Use search_meetings to find ids.") from error


def meeting_header(meeting: Meeting) -> str:
    """
    Name a meeting at the top of a page

    Args:
        meeting (Meeting): meeting row
    Returns:
        str: title, date and duration
    """
    return f"# {meeting.title} ({meeting.created.isoformat(timespec='minutes')}, {format_timestamp(meeting.duration)})"


def read_meeting_notes(args: ToolArgs) -> str:
    """
    Read the AI notes of a meeting: one kind, or all of them

    Args:
        args (ToolArgs): id, kind, start
    Returns:
        str: page of Markdown
    Raises:
        ToolError: when the kind is unknown or the meeting has no such notes
    """
    meeting = find_meeting(args.required_text("id"))
    notes = store.resolved_notes(meeting)
    kind = args.text("kind")
    if kind is not None and kind not in NOTE_KEYS:
        raise ToolError(f"Unknown kind '{kind}'. Kinds: {', '.join(NOTE_KEYS)}.")
    chosen = notes if kind is None else {key: text for key, text in notes.items() if key == kind}
    sections = sections_of(chosen)
    if not sections:
        raise ToolError("This meeting has no such AI notes yet; read its transcript with read_meeting_transcript.")
    text = "\n\n".join(f"## {label}\n\n{markdown}" for label, markdown in sections)
    return paged_text(f"{meeting_header(meeting)}\n\n{text}", args.integer("start", 0))


def parse_clock(value: Optional[str], name: str) -> Optional[float]:
    """
    Parse a position in a meeting: seconds, MM:SS or HH:MM:SS

    Args:
        value (Optional[str]): text
        name (str): argument name, for the error
    Returns:
        Optional[float]: seconds, None when absent
    Raises:
        ToolError: when malformed
    """
    if value is None:
        return None
    parts = value.split(TIME_SEPARATOR)
    try:
        numbers = [float(part) for part in parts]
    except ValueError as error:
        raise ToolError(f"Argument '{name}' must be a time like 01:05:30, 12:40 or 95.") from error
    if len(numbers) > MAX_TIME_PARTS:
        raise ToolError(f"Argument '{name}' must be a time like 01:05:30, 12:40 or 95.")
    seconds = 0.0
    for number in numbers:
        seconds = seconds * SECONDS_PER_UNIT + number
    return seconds


def window_segments(segments: Sequence[Segment], since: Optional[float], until: Optional[float]) -> List[Segment]:
    """
    Keep the transcript lines that overlap a time window

    Args:
        segments (Sequence[Segment]): transcript lines
        since (Optional[float]): window start in seconds, None for the beginning
        until (Optional[float]): window end in seconds, None for the end
    Returns:
        List[Segment]: kept lines
    """
    return [
        segment
        for segment in segments
        if (since is None or segment.end > since) and (until is None or segment.start < until)
    ]


def format_line(line: Line) -> str:
    """
    Write a speaker turn as a transcript line

    Args:
        line (Line): speaker turn
    Returns:
        str: "[HH:MM:SS] Speaker: text", without speaker when unknown
    """
    who = f" {line.speaker}:" if line.speaker else ""
    return f"[{format_timestamp(line.start)}]{who} {line.text}"


def read_meeting_transcript(args: ToolArgs) -> str:
    """
    Read the transcript of a meeting, page by page, optionally one speaker or a time window

    Args:
        args (ToolArgs): id, speaker, from_time, to_time, start
    Returns:
        str: page of "[HH:MM:SS] Speaker: text" lines
    Raises:
        ToolError: when the meeting has no transcript or nothing matches
    """
    meeting = find_meeting(args.required_text("id"))
    segments, source = transcript_of(meeting)
    if not segments:
        raise ToolError("This meeting has no transcript yet.")
    names = store.speaker_names(meeting)
    window = (parse_clock(args.text("from_time"), "from_time"), parse_clock(args.text("to_time"), "to_time"))
    speaker = (args.text("speaker") or "").lower()
    kept = [line for line in lines_of(window_segments(segments, *window), names) if speaker in line.speaker.lower()]
    if not kept:
        raise ToolError("No transcript line matches this speaker and time window.")
    header = f"{meeting_header(meeting)}{LIVE_NOTE if source == 'live' else ''}"
    body = "\n".join(format_line(line) for line in kept)
    return paged_text(f"{header}\n\n{body}", args.integer("start", 0))


def meeting_document(meeting_id: str) -> str:
    """
    Write a whole meeting as text for the assistant: speakers, AI notes, then the transcript

    Args:
        meeting_id (str): meeting id
    Returns:
        str: Markdown document
    Raises:
        LookupError: when the meeting does not exist
    """
    meeting = store.get_meeting(meeting_id)
    segments, source = transcript_of(meeting)
    lines = lines_of(segments, store.speaker_names(meeting))
    speakers = sorted({line.speaker for line in lines if line.speaker})
    parts = [f"{meeting_header(meeting)}\nMeeting id: {meeting.id}"]
    if speakers:
        parts.append(f"Speakers: {', '.join(speakers)}")
    parts += [f"## {label}\n\n{markdown}" for label, markdown in sections_of(store.resolved_notes(meeting))]
    transcript = "\n".join(format_line(line) for line in lines) or NO_TRANSCRIPT
    parts.append(f"## Transcript{LIVE_NOTE if source == 'live' else ''}\n\n{transcript}")
    return "\n\n".join(parts)


def make_meeting_pdf(args: ToolArgs) -> JsonRow:
    """
    Make the PDF of a meeting as a temporary file (to attach to a mail or save to the library)

    Args:
        args (ToolArgs): id, notes, transcript, timestamps, overview, speakers
    Returns:
        JsonRow: path, size and how to use it
    Raises:
        ToolError: when the meeting or a note kind is unknown
    """
    meeting = find_meeting(args.required_text("id"))
    kinds = args.strings("notes") if args.has("notes") else pdf.note_choices(meeting)
    unknown = [kind for kind in kinds if kind not in NOTE_KEYS]
    if unknown:
        raise ToolError(f"Unknown note kinds {', '.join(unknown)}. Kinds: {', '.join(NOTE_KEYS)}.")
    options = pdf.PdfOptions(
        overview=args.flag("overview", True),
        speakers=args.flag("speakers", True),
        notes=tuple(kinds),
        transcript=args.flag("transcript", False),
        timestamps=args.flag("timestamps", True),
    )
    name, document = pdf.meeting_pdf(meeting.id, options)
    path = new_temp_path(name)
    path.write_bytes(document)
    return {"path": str(path), "bytes": len(document), "kept_days": TEMP_FILE_DAYS, "use": USAGE_HINT}


MEETING_ID_PARAM = ToolParam("id", "string", "meeting id from search_meetings", required=True)

MEETING_TOOLS = (
    Tool(
        "search_meetings",
        "Find recorded or transcribed meetings, newest first: by words said or written in their AI notes, "
        "by speaker, by date. Gives speakers, available AI notes, a summary preview and quotes "
        "(timestamp, speaker) of the matching turns. Empty query: latest meetings.",
        search_meetings,
        (
            ToolParam("query", "string", "words to find (all must appear: title, notes or transcript)"),
            ToolParam("speaker", "string", "part of a speaker name"),
            ToolParam("start_date", "string", "first day, YYYY-MM-DD"),
            ToolParam("end_date", "string", "last day included, YYYY-MM-DD"),
            ToolParam("limit", "integer", f"maximum meetings (default {DEFAULT_MEETING_LIMIT})"),
        ),
        group="meetings",
        taints=always_taints,
    ),
    Tool(
        "read_meeting_notes",
        "Read the AI notes of a meeting (Markdown): summary, notes, per-speaker notes, to-dos, decisions, "
        "open questions. Fastest way to know what a meeting said; read the transcript for exact words.",
        read_meeting_notes,
        (
            MEETING_ID_PARAM,
            ToolParam("kind", "string", f"one of {', '.join(NOTE_KEYS)} (default: all)"),
            START_PARAM,
        ),
        group="meetings",
        taints=always_taints,
    ),
    Tool(
        "read_meeting_transcript",
        "Read what was said in a meeting, as '[HH:MM:SS] Speaker: text' lines, page by page. "
        "Narrow it to one speaker or a time window (e.g. around a quote from search_meetings).",
        read_meeting_transcript,
        (
            MEETING_ID_PARAM,
            ToolParam("speaker", "string", "part of a speaker name"),
            ToolParam("from_time", "string", "start of the window: HH:MM:SS, MM:SS or seconds"),
            ToolParam("to_time", "string", "end of the window: HH:MM:SS, MM:SS or seconds"),
            START_PARAM,
        ),
        group="meetings",
        taints=always_taints,
    ),
    Tool(
        "make_meeting_pdf",
        "Make a PDF of a meeting (title, date, people, speaking times, chosen AI notes, optional transcript) "
        "as a temporary file. Attach its path with draft_mail / update_mail_draft, or keep it with "
        f"save_temp_file_to_library. Deleted after {TEMP_FILE_DAYS} days.",
        make_meeting_pdf,
        (
            MEETING_ID_PARAM,
            ToolParam("notes", "string[]", f"AI note kinds to include, among {', '.join(NOTE_KEYS)} (default: all written)"),
            ToolParam("transcript", "boolean", "include the full transcript (default false)"),
            ToolParam("timestamps", "boolean", "show times in the transcript (default true)"),
            ToolParam("overview", "boolean", "include date, length and people (default true)"),
            ToolParam("speakers", "boolean", "include the speaking time table (default true)"),
        ),
        group="meetings",
        taints=always_taints,
    ),
)
