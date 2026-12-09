"""Time, activity and paper tools: hour sums, agenda, free slots, activity per day, OpenAlex."""

import json
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from controllers.activity.agenda_ics import CalendarEvent
from controllers.activity.base import Activity
from controllers.assistant import activity_tools, calendar_tools
from controllers.assistant.calendar_tools import LocalEvent
from controllers.assistant.registry import ToolArgs, ToolError
from controllers.assistant.web_fetch import FetchedPage

PARIS = ZoneInfo("Europe/Paris")
DAY = date(2026, 1, 5)


def entry(day: str, hours: float, project: str | None) -> dict[str, object]:
    """
    Build a time entry row as search_calendar_records returns it

    Args:
        day (str): ISO day
        hours (float): time spent
        project (Optional[str]): primary project
    Returns:
        dict[str, object]: row
    """
    return {"date": datetime.fromisoformat(day), "time_spent": hours, "projects": [project] if project else []}


def test_summarize_hours_per_group() -> None:
    """
    Sum hours per project (largest first), per ISO week and per day

    Returns:
        None
    """
    rows = [entry("2026-01-05", 2, "A"), entry("2026-01-06", 3.5, "B"), entry("2026-01-12", 1, None)]
    assert calendar_tools.summarize_hours(rows, "project") == {
        "total_hours": 6.5, "by_project": {"B": 3.5, "A": 2.0, "(no project)": 1.0}}
    assert calendar_tools.summarize_hours(rows, "week")["by_week"] == {"2026-W02": 5.5, "2026-W03": 1.0}
    assert list(calendar_tools.summarize_hours(rows, "day")["by_day"]) == ["2026-01-05", "2026-01-06", "2026-01-12"]


def test_time_summary_validates_grouping() -> None:
    """
    Refuse an unknown grouping

    Returns:
        None
    """
    with pytest.raises(ToolError, match="group_by"):
        calendar_tools.time_summary(ToolArgs({"start_date": "2026-01-01", "end_date": "2026-01-31", "group_by": "month"}))


def local_event(start: str, minutes: int, title: str = "Meeting") -> LocalEvent:
    """
    Build a local timed event on DAY

    Args:
        start (str): HH:MM
        minutes (int): duration
        title (str): title
    Returns:
        LocalEvent: event
    """
    begin = datetime.combine(DAY, time.fromisoformat(start))
    return LocalEvent(title, begin, begin + timedelta(minutes=minutes), False, "Work", "")


def test_free_slots_between_events() -> None:
    """
    Find gaps of the minimum length inside working hours, merging overlaps

    Returns:
        None
    """
    events = [local_event("10:00", 60), local_event("10:30", 60), local_event("14:00", 30)]
    slots = calendar_tools.free_slots(events, DAY, (time(9), time(18)), timedelta(minutes=60))
    assert [(start.strftime("%H:%M"), end.strftime("%H:%M")) for start, end in slots] == [
        ("09:00", "10:00"), ("11:30", "14:00"), ("14:30", "18:00")]


def test_to_local_converts_timed_events_only() -> None:
    """
    Shift timed events from UTC to the user zone, keep all-day dates

    Returns:
        None
    """
    timed = CalendarEvent("u", "Call", datetime(2026, 7, 1, 8, 0), timedelta(hours=1), False, "Work")
    all_day = CalendarEvent("v", "Holiday", datetime(2026, 7, 1), timedelta(days=1), True, "Work")
    assert calendar_tools.to_local(timed, PARIS).start == datetime(2026, 7, 1, 10, 0)
    assert calendar_tools.to_local(all_day, PARIS).start == datetime(2026, 7, 1)


def test_search_calendar_filters_by_text(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Return matching events with local times; refuse too long ranges

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    monkeypatch.setattr(calendar_tools, "agenda_events", lambda first, last: [local_event("09:30", 30, "Standup"), local_event("15:00", 60)])
    rows = calendar_tools.search_calendar(ToolArgs({"start_date": "2026-01-05", "query": "stand"}))
    assert rows == [{"title": "Standup", "day": "2026-01-05", "calendar": "Work", "start": "09:30", "end": "10:00"}]
    with pytest.raises(ToolError, match="at most"):
        calendar_tools.search_calendar(ToolArgs({"start_date": "2026-01-01", "end_date": "2026-03-01"}))


def test_activity_grouped_by_local_day() -> None:
    """
    Convert activity times to the user zone and group lines per day in time order

    Returns:
        None
    """
    late = Activity("1", "github", "commit", datetime(2026, 1, 5, 23, 30), "Fix bug")
    early = Activity("2", "mail", "sent", datetime(2026, 1, 5, 8, 0), "Report")
    days = activity_tools.by_local_day([late, early], PARIS)
    assert days == {"2026-01-05": ["[09:00] mail/sent — Report"], "2026-01-06": ["[00:30] github/commit — Fix bug"]}


def test_activity_window_limits() -> None:
    """
    Refuse reversed or too long periods

    Returns:
        None
    """
    with pytest.raises(ToolError):
        activity_tools.activity_window(date(2026, 2, 1), date(2026, 1, 1), PARIS)
    with pytest.raises(ToolError):
        activity_tools.activity_window(date(2026, 1, 1), date(2026, 3, 1), PARIS)


def test_search_papers_reads_openalex(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Turn OpenAlex works into rows with authors, venue and the rebuilt abstract

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    work = {
        "display_name": "Attention Is All You Need",
        "publication_year": 2017,
        "authorships": [{"author": {"display_name": f"Author {index}"}} for index in range(8)],
        "primary_location": {"source": {"display_name": "NeurIPS"}},
        "doi": "https://doi.org/10.x",
        "cited_by_count": 100000,
        "open_access": {"oa_url": "https://arxiv.org/pdf/1706.03762"},
        "abstract_inverted_index": {"Transformers": [0], "are": [1], "great": [2]},
    }
    urls: list[str] = []

    def fake_fetch(url: str) -> FetchedPage:
        urls.append(url)
        return FetchedPage(url, "application/json", "utf-8", json.dumps({"results": [work]}).encode())

    monkeypatch.setattr(activity_tools, "fetch", fake_fetch)
    rows = activity_tools.search_papers(ToolArgs({"query": "transformer", "from_year": "2017", "sort": "citations"}))
    assert rows[0]["venue"] == "NeurIPS" and rows[0]["abstract"] == "Transformers are great"
    assert rows[0]["authors"][-1] == "et al." and len(rows[0]["authors"]) == activity_tools.MAX_AUTHORS + 1
    assert "filter=from_publication_date%3A2017-01-01" in urls[0] and "sort=cited_by_count%3Adesc" in urls[0]
