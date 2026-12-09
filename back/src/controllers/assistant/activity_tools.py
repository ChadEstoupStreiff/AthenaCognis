"""Activity & research tools: the user's logged activity over a period, and scholarly paper search."""

import json
from collections import defaultdict
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from controllers.activity.base import (
    Activity,
    InvalidRangeError,
    SourceUnavailableError,
    TimeRange,
)
from controllers.activity.generation_schedule import read_zone
from controllers.activity.registry import IMPLEMENTED
from controllers.assistant.calendar_tools import parse_day
from controllers.assistant.registry import Tool, ToolArgs, ToolError, ToolParam, always_taints
from controllers.assistant.web_fetch import fetch
from views.settings import get_setting

PER_SOURCE_LIMIT = 80
MAX_ACTIVITY_DAYS = 31
OPENALEX_URL = "https://api.openalex.org/works"
OPENALEX_FIELDS = (
    "display_name,publication_year,authorships,primary_location,doi,cited_by_count,open_access,abstract_inverted_index"
)
DEFAULT_PAPER_LIMIT = 8
MAX_PAPER_LIMIT = 25
MAX_AUTHORS = 6
ABSTRACT_CHARS = 600
UTC_ZONE = ZoneInfo("UTC")

JsonRow = dict[str, object]


def activity_window(first: date, last: date, zone: ZoneInfo) -> TimeRange:
    """
    UTC window covering local days first..last

    Args:
        first (date): first day
        last (date): last day included
        zone (ZoneInfo): user zone
    Returns:
        TimeRange: window
    Raises:
        ToolError: when reversed or too long
    """
    if last < first or (last - first).days >= MAX_ACTIVITY_DAYS:
        raise ToolError(f"Give a period of 1 to {MAX_ACTIVITY_DAYS} days, end after start.")
    start = datetime.combine(first, time.min, zone).astimezone(UTC_ZONE).replace(tzinfo=None)
    end = datetime.combine(last + timedelta(days=1), time.min, zone).astimezone(UTC_ZONE).replace(tzinfo=None)
    try:
        return TimeRange(start, end)
    except InvalidRangeError as error:
        raise ToolError(str(error)) from error


def collect_activities(window: TimeRange, wanted: set[str]) -> tuple[list[Activity], list[str]]:
    """
    Read the activities of every active source (or the wanted ones)

    Args:
        window (TimeRange): time window
        wanted (set[str]): source keys to keep, empty for all
    Returns:
        tuple[list[Activity], list[str]]: activities, and sources that failed
    """
    found: list[Activity] = []
    failures: list[str] = []
    for source in IMPLEMENTED:
        if wanted and source.key not in wanted:
            continue
        try:
            found += source.activities(window, PER_SOURCE_LIMIT)
        except (SourceUnavailableError, ValueError) as error:
            failures.append(f"{source.key}: {error}")
    return found, failures


def by_local_day(activities: list[Activity], zone: ZoneInfo) -> dict[str, list[str]]:
    """
    Group activity lines per local day, in time order

    Args:
        activities (list[Activity]): activities (naive UTC times)
        zone (ZoneInfo): user zone
    Returns:
        dict[str, list[str]]: day → "[HH:MM] source/kind — title…" lines
    """
    days: dict[str, list[tuple[datetime, str]]] = defaultdict(list)
    for item in activities:
        local = item.occurred_at.replace(tzinfo=UTC_ZONE).astimezone(zone).replace(tzinfo=None)
        line = replace(item, occurred_at=local).ai_context()
        days[local.date().isoformat()].append((local, line))
    return {day: [line for _moment, line in sorted(lines)] for day, lines in sorted(days.items())}


def get_activity(args: ToolArgs) -> JsonRow:
    """
    List what the user did over a period, per day, from the Activity sources

    Args:
        args (ToolArgs): start_date, end_date, sources
    Returns:
        JsonRow: activity lines per day, failed sources, available source keys
    """
    first = parse_day(args.required_text("start_date"), "start_date")
    end_text = args.text("end_date")
    last = parse_day(end_text, "end_date") if end_text else first
    zone = read_zone(get_setting)
    activities, failures = collect_activities(activity_window(first, last, zone), set(args.strings("sources")))
    result: JsonRow = {"days": by_local_day(activities, zone) or "No activity recorded.",
                       "sources": [source.key for source in IMPLEMENTED if source.state() == "active"]}
    if failures:
        result["failed_sources"] = failures
    return result


def abstract_text(inverted: object) -> str:
    """
    Rebuild an OpenAlex abstract from its inverted index

    Args:
        inverted (object): {word: [positions]} or None
    Returns:
        str: abstract, cut to ABSTRACT_CHARS
    """
    if not isinstance(inverted, dict):
        return ""
    words = {position: word for word, positions in inverted.items() for position in positions if isinstance(position, int)}
    text = " ".join(words[index] for index in sorted(words))
    return text if len(text) <= ABSTRACT_CHARS else text[:ABSTRACT_CHARS] + "…"


def paper_row(work: dict[str, object]) -> JsonRow:
    """
    Describe one OpenAlex work

    Args:
        work (dict[str, object]): OpenAlex work
    Returns:
        JsonRow: title, authors, year, venue, citations, links, abstract
    """
    authorships = work.get("authorships") or []
    authors = [
        str((item.get("author") or {}).get("display_name"))
        for item in authorships[:MAX_AUTHORS]  # type: ignore[index]
        if isinstance(item, dict)
    ]
    location = work.get("primary_location") or {}
    source = location.get("source") or {} if isinstance(location, dict) else {}
    access = work.get("open_access") or {}
    return {
        "title": work.get("display_name"),
        "authors": authors + (["et al."] if len(authorships) > MAX_AUTHORS else []),  # type: ignore[arg-type]
        "year": work.get("publication_year"),
        "venue": source.get("display_name") if isinstance(source, dict) else None,
        "citations": work.get("cited_by_count"),
        "doi": work.get("doi"),
        "pdf": access.get("oa_url") if isinstance(access, dict) else None,
        "abstract": abstract_text(work.get("abstract_inverted_index")),
    }


def search_papers(args: ToolArgs) -> list[JsonRow]:
    """
    Search scholarly papers (OpenAlex): title, authors, year, venue, citations, DOI, open PDF, abstract

    Args:
        args (ToolArgs): query, limit, from_year, sort
    Returns:
        list[JsonRow]: papers
    Raises:
        ToolError: when OpenAlex answers badly
    """
    limit = min(MAX_PAPER_LIMIT, max(1, args.integer("limit", DEFAULT_PAPER_LIMIT)))
    params: dict[str, str | int] = {"search": args.required_text("query"), "per-page": limit, "select": OPENALEX_FIELDS}
    from_year = args.text("from_year")
    if from_year:
        params["filter"] = f"from_publication_date:{from_year[:4]}-01-01"
    if args.text("sort") == "citations":
        params["sort"] = "cited_by_count:desc"
    page = fetch(f"{OPENALEX_URL}?{urlencode(params)}")
    try:
        works = json.loads(page.text()).get("results", [])
    except (json.JSONDecodeError, AttributeError) as error:
        raise ToolError("OpenAlex answered with something else than JSON.") from error
    return [paper_row(work) for work in works if isinstance(work, dict)]


ACTIVITY_TOOLS = (
    Tool(
        "get_activity",
        "List what the user did over a period, per day: mail, files, tasks, time, agenda, GitHub, Overleaf, "
        "ActivityWatch… (the Activity page sources). Good for weekly reports and \"what did I do\".",
        get_activity,
        (
            ToolParam("start_date", "string", "first day, YYYY-MM-DD", required=True),
            ToolParam("end_date", "string", f"last day included (default: start_date), at most {MAX_ACTIVITY_DAYS} days"),
            ToolParam("sources", "string[]", "only these source keys, e.g. github, mail (default: all active)"),
        ),
        group="activity",
    ),
    Tool(
        "search_papers",
        "Search scholarly papers (OpenAlex): title, authors, year, venue, citation count, DOI, open-access PDF "
        "and abstract. Prefer it over web_search for research literature.",
        search_papers,
        (
            ToolParam("query", "string", "topic or title words", required=True),
            ToolParam("limit", "integer", f"maximum papers (default {DEFAULT_PAPER_LIMIT})"),
            ToolParam("from_year", "string", "only papers published since this year, e.g. 2022"),
            ToolParam("sort", "string", "relevance (default) or citations"),
        ),
        group="activity",
        taints=always_taints,
    ),
)
