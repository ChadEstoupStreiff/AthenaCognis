import io
import json
from datetime import datetime
from pathlib import Path

import pytest

from controllers.assistant import context_items, meeting_tools
from controllers.assistant.catalog import ALL_TOOLS
from controllers.assistant.item_tools import read_item, reads_outside_content
from controllers.assistant.meeting_tools import (
    parse_clock,
    read_meeting_notes,
    read_meeting_transcript,
    search_meetings,
)
from controllers.assistant.registry import ToolArgs, ToolError
from controllers.meetings import store
from controllers.meetings.transcript import Segment
from db.models import Meeting

BUDGET_DAY = datetime(2026, 3, 2, 10, 0)
HIRING_DAY = datetime(2026, 3, 9, 14, 0)


def add_meeting(title: str, created: datetime, segments: list[Segment], names: dict[str, str]) -> str:
    """
    Store an uploaded meeting with a final transcript and speaker names

    Args:
        title (str): meeting title
        created (datetime): meeting date
        segments (list[Segment]): final transcript
        names (dict[str, str]): speaker names
    Returns:
        str: meeting id
    """
    meeting_id = store.create_upload(f"{title}.mp3", io.BytesIO(b"x"))
    store.store_result(meeting_id, segments, "en", segments[-1].end)
    store.rename_speakers(meeting_id, names)
    store.rename(meeting_id, title)
    with store.get_db() as db:
        db.get(Meeting, meeting_id).created = created  # type: ignore[union-attr]
        db.commit()
    return meeting_id


@pytest.fixture
def meetings(assistant_env: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> dict[str, str]:
    """
    Create two meetings: a budget review with AI notes and a hiring meeting

    Args:
        assistant_env (Path): assistant tools on the test database
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
        tmp_path (Path): temporary directory
    Returns:
        dict[str, str]: meeting id per name
    """
    monkeypatch.setattr(store, "MEETINGS_ROOT", tmp_path / ".meetings")
    monkeypatch.setattr(meeting_tools, "get_setting", lambda key, default=None: "")
    budget = add_meeting(
        "Budget review",
        BUDGET_DAY,
        [
            Segment(0.0, 5.0, "We must cut travel costs.", "SPEAKER_00"),
            Segment(65.0, 70.0, "Marketing budget stays the same.", "SPEAKER_01"),
            Segment(130.0, 135.0, "Travel costs drop by ten percent.", "SPEAKER_00"),
        ],
        {"SPEAKER_00": "Ana", "SPEAKER_01": "Bob"},
    )
    store.save_note(budget, "summary", "Travel spending is cut.")
    store.save_note(budget, "todos", "- [ ] Ana: new travel policy")
    hiring = add_meeting(
        "Hiring", HIRING_DAY, [Segment(0.0, 4.0, "We hire two engineers.", "SPEAKER_00")], {"SPEAKER_00": "Chloé"}
    )
    return {"budget": budget, "hiring": hiring}


def test_search_lists_latest_meetings_without_query(meetings: dict[str, str]) -> None:
    """
    List every meeting newest first, with speakers and available notes

    Args:
        meetings (dict[str, str]): meeting ids
    Returns:
        None
    """
    found = search_meetings(ToolArgs({}))
    assert [row["id"] for row in found] == [meetings["hiring"], meetings["budget"]]
    budget = found[1]
    assert budget["speakers"] == ["Ana", "Bob"]
    assert budget["notes"] == ["summary", "todos"]
    assert budget["summary_preview"] == "Travel spending is cut."
    assert budget["transcript"] == "final"


def test_search_quotes_matching_turns(meetings: dict[str, str]) -> None:
    """
    Keep meetings holding every word and quote the best turns with their time and speaker

    Args:
        meetings (dict[str, str]): meeting ids
    Returns:
        None
    """
    found = search_meetings(ToolArgs({"query": "travel costs"}))
    assert [row["id"] for row in found] == [meetings["budget"]]
    assert found[0]["matches"] == [
        {"time": "00:00:00", "speaker": "Ana", "text": "We must cut travel costs."},
        {"time": "00:02:10", "speaker": "Ana", "text": "Travel costs drop by ten percent."},
    ]


def test_search_filters_by_speaker_and_dates(meetings: dict[str, str]) -> None:
    """
    Keep meetings where the speaker talks, within the given days

    Args:
        meetings (dict[str, str]): meeting ids
    Returns:
        None
    """
    assert [row["id"] for row in search_meetings(ToolArgs({"speaker": "chlo"}))] == [meetings["hiring"]]
    in_range = search_meetings(ToolArgs({"start_date": "2026-03-01", "end_date": "2026-03-02"}))
    assert [row["id"] for row in in_range] == [meetings["budget"]]


def test_read_notes_one_kind_or_all(meetings: dict[str, str]) -> None:
    """
    Read one kind of AI notes, or all of them under headings

    Args:
        meetings (dict[str, str]): meeting ids
    Returns:
        None
    """
    todos = read_meeting_notes(ToolArgs({"id": meetings["budget"], "kind": "todos"}))
    assert "## To-dos" in todos and "new travel policy" in todos and "## Summary" not in todos
    every = read_meeting_notes(ToolArgs({"id": meetings["budget"]}))
    assert every.index("## Summary") < every.index("## To-dos")


def test_read_notes_refuses_missing_notes(meetings: dict[str, str]) -> None:
    """
    Point to the transcript when a meeting has no notes, and refuse unknown kinds

    Args:
        meetings (dict[str, str]): meeting ids
    Returns:
        None
    """
    with pytest.raises(ToolError, match="read_meeting_transcript"):
        read_meeting_notes(ToolArgs({"id": meetings["hiring"]}))
    with pytest.raises(ToolError, match="Unknown kind"):
        read_meeting_notes(ToolArgs({"id": meetings["budget"], "kind": "poem"}))
    with pytest.raises(ToolError, match="search_meetings"):
        read_meeting_notes(ToolArgs({"id": "missing"}))


def test_read_transcript_by_speaker_and_window(meetings: dict[str, str]) -> None:
    """
    Read the named transcript, narrowed to a speaker or a time window

    Args:
        meetings (dict[str, str]): meeting ids
    Returns:
        None
    """
    whole = read_meeting_transcript(ToolArgs({"id": meetings["budget"]}))
    assert "# Budget review" in whole and "[00:01:05] Bob: Marketing budget stays the same." in whole
    ana = read_meeting_transcript(ToolArgs({"id": meetings["budget"], "speaker": "ana"}))
    assert "Bob" not in ana and "[00:02:10] Ana" in ana
    window = read_meeting_transcript(ToolArgs({"id": meetings["budget"], "from_time": "1:00", "to_time": "120"}))
    assert "Bob" in window and "Ana" not in window
    with pytest.raises(ToolError, match="No transcript line"):
        read_meeting_transcript(ToolArgs({"id": meetings["budget"], "speaker": "Zoe"}))


def test_parse_clock_formats() -> None:
    """
    Read seconds, MM:SS and HH:MM:SS, refuse anything else

    Returns:
        None
    """
    assert parse_clock("95", "t") == 95
    assert parse_clock("12:40", "t") == 760
    assert parse_clock("01:05:30", "t") == 3930
    assert parse_clock(None, "t") is None
    for bad in ("abc", "1:2:3:4"):
        with pytest.raises(ToolError):
            parse_clock(bad, "t")


def test_meeting_tools_are_offered_in_their_group() -> None:
    """
    Offer the read-only meeting tools (PDF maker included) in the Meetings section, marked as bringing outside text

    Returns:
        None
    """
    tools = {tool.name: tool for tool in ALL_TOOLS if tool.group == "meetings"}
    assert set(tools) == {"search_meetings", "read_meeting_notes", "read_meeting_transcript", "make_meeting_pdf"}
    assert all(not tool.writes and tool.taints({}) for tool in tools.values())
    assert json.dumps(tools["read_meeting_transcript"].schema())
    assert json.dumps(tools["make_meeting_pdf"].schema())


def test_meetings_are_attachable_items(meetings: dict[str, str]) -> None:
    """
    Find meetings in the attach picker and render them with notes and transcript, read page by page

    Args:
        meetings (dict[str, str]): meeting ids
    Returns:
        None
    """
    found = context_items.search_items("meeting", "travel")
    assert [(item.ref, item.title, item.date) for item in found] == [(meetings["budget"], "Budget review", "2026-03-02")]
    assert found[0].subtitle == "00:02:15 · Ana · Bob"
    assert context_items.item_title("meeting", meetings["hiring"]) == "Hiring"
    block = context_items.render_attachment(context_items.Attachment("meeting", meetings["budget"], "Budget review"))
    assert block.index("## Summary") < block.index("## Transcript") < block.index("[00:01:05] Bob: Marketing")
    assert "Chloé" in read_item(ToolArgs({"item": f"meeting:{meetings['hiring']}"}))
    missing = context_items.render_attachment(context_items.Attachment("meeting", "gone", "Old"))
    assert context_items.MISSING_ITEM in missing
    assert reads_outside_content({"item": "meeting:x"})
