"""Semantic map of the research library: AI themes of the papers, and which paper belongs where."""

import json
import logging
import re
from datetime import UTC, datetime
from typing import Callable, Dict, List, Optional, Set, Tuple

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select

from controllers.SummarizeManager import SummaryRecord
from db import StockPile, get_db
from tools.prompts import render
from views.settings import get_setting

SETTING_PREFIX = "research_map"
FALLBACK_PREFIX = "research"
STORE_KEY = "sota_semantic_map"
MIN_MAP_PAPERS = 2
MAX_MAP_PAPERS = 150
MIN_THEMES = 2
MAX_THEMES = 16
MAX_THEMES_PER_PAPER = 3
PAPERS_PER_THEME = 2
MAX_SUMMARY_CHARS = 600
MAX_KEYWORDS = 8
MAX_LABEL_CHARS = 60
MAX_DESCRIPTION_CHARS = 300
MAX_THEME_ID_CHARS = 20
MAX_PATH_CHARS = 1024
MAX_TITLE_CHARS = 500
MAX_YEAR_CHARS = 10
MAX_STORED_BYTES = 60_000
NO_SUMMARY = "(no summary)"

SummaryLookup = Callable[[str], Optional[SummaryRecord]]
LlmCall = Callable[[str], str]
JSON_OBJECT = re.compile(r"\{.*\}", re.DOTALL)

logger = logging.getLogger(__name__)


class MapError(Exception):
    """The papers or the AI answer cannot make a semantic map."""


def parse_json_object(answer: str) -> Dict[str, object]:
    """
    Extract the first JSON object of an LLM answer

    Args:
        answer (str): raw LLM answer
    Returns:
        Dict[str, object]: decoded object
    Raises:
        MapError: when the answer holds no JSON object
    """
    match = JSON_OBJECT.search(answer)
    if match is None:
        raise MapError("The AI answer holds no JSON object.")
    try:
        value = json.loads(match.group(0))
    except json.JSONDecodeError as error:
        raise MapError("The AI answer is not valid JSON.") from error
    if not isinstance(value, dict):
        raise MapError("The AI answer is not a JSON object.")
    return value


class MapPaper(BaseModel):
    """A library paper sent for the map."""

    path: str = Field(min_length=1, max_length=MAX_PATH_CHARS)
    title: str = Field(default="", max_length=MAX_TITLE_CHARS)
    year: str = Field(default="", max_length=MAX_YEAR_CHARS)


class MapTheme(BaseModel):
    """A theme of the map, optionally nested under a top-level theme."""

    id: str
    label: str
    parent: Optional[str] = None
    description: str = ""


class MapAssignment(BaseModel):
    """Themes a paper belongs to, most relevant first."""

    path: str
    themes: List[str]


class SemanticMap(BaseModel):
    """Generated map, with the papers it was generated from."""

    generated_at: str
    paths: List[str]
    themes: List[MapTheme]
    papers: List[MapAssignment]


def routing_prefix() -> str:
    """
    Settings prefix of map requests (Paper search routing until Semantic map is set)

    Returns:
        str: "research_map" when research_map_type is set, "research" otherwise
    """
    return SETTING_PREFIX if get_setting(f"{SETTING_PREFIX}_type") else FALLBACK_PREFIX


def clip(text: object, limit: int) -> str:
    """
    Collapse the whitespace of a value and cap its length

    Args:
        text (object): value (non-strings give "")
        limit (int): maximum characters
    Returns:
        str: clean text
    """
    return " ".join(text.split())[:limit] if isinstance(text, str) else ""


def describe_paper(number: int, paper: MapPaper, summary: Optional[SummaryRecord]) -> str:
    """
    Describe one paper for the LLM: number, title, year, keywords, summary excerpt

    Args:
        number (int): 1-based paper number
        paper (MapPaper): paper
        summary (Optional[SummaryRecord]): stored summary, None when absent
    Returns:
        str: paper block
    """
    title = clip(paper.title, MAX_TITLE_CHARS) or paper.path.rsplit("/", 1)[-1]
    year = clip(paper.year, MAX_YEAR_CHARS)
    keywords = summary["keywords"][:MAX_KEYWORDS] if summary else []
    text = clip(summary["summary"], MAX_SUMMARY_CHARS) if summary else ""
    return render(
        "research.map_paper",
        number=number,
        title=title,
        year=f" ({year})" if year else "",
        keywords=", ".join(keywords) or "-",
        summary=text or NO_SUMMARY,
    ).strip()


def theme_range(count: int) -> Tuple[int, int]:
    """
    Number of themes to ask for a library size

    Args:
        count (int): papers
    Returns:
        Tuple[int, int]: minimum and maximum themes
    """
    most = max(MIN_THEMES + 1, min(MAX_THEMES, count // PAPERS_PER_THEME + MIN_THEMES))
    return MIN_THEMES, most


def build_map_prompt(papers: List[MapPaper], summaries: SummaryLookup) -> str:
    """
    Build the semantic map prompt

    Args:
        papers (List[MapPaper]): papers
        summaries (SummaryLookup): path → stored summary
    Returns:
        str: prompt
    """
    blocks = [
        describe_paper(number, paper, summaries(paper.path))
        for number, paper in enumerate(papers, start=1)
    ]
    least, most = theme_range(len(papers))
    return render(
        "research.semantic_map",
        papers="\n\n".join(blocks),
        count=len(papers),
        min_themes=least,
        max_themes=most,
        max_per_paper=MAX_THEMES_PER_PAPER,
    )


def raw_themes(values: object) -> List[MapTheme]:
    """
    Read the themes of the answer: unique ids, clean labels, parents as written

    Args:
        values (object): decoded "themes" value
    Returns:
        List[MapTheme]: at most MAX_THEMES themes
    """
    themes: Dict[str, MapTheme] = {}
    for value in values if isinstance(values, list) else []:
        if not isinstance(value, dict):
            continue
        theme_id = clip(str(value.get("id", "")), MAX_THEME_ID_CHARS)
        label = clip(value.get("label"), MAX_LABEL_CHARS)
        if theme_id and label and theme_id not in themes:
            parent = value.get("parent")
            themes[theme_id] = MapTheme(
                id=theme_id,
                label=label,
                parent=str(parent) if parent is not None else None,
                description=clip(value.get("description"), MAX_DESCRIPTION_CHARS),
            )
    return list(themes.values())[:MAX_THEMES]


def nest_themes(themes: List[MapTheme]) -> List[MapTheme]:
    """
    Keep only parents that are top-level themes (one nesting level, no cycle)

    Args:
        themes (List[MapTheme]): themes, parents as written
    Returns:
        List[MapTheme]: themes, invalid parents removed
    """
    ids = {theme.id for theme in themes}
    top = {theme.id for theme in themes if theme.parent not in ids or theme.parent == theme.id}
    return [
        theme.copy(update={"parent": theme.parent if theme.parent in top - {theme.id} else None})
        for theme in themes
    ]


def paper_number(value: object, count: int) -> Optional[int]:
    """
    Read a 1-based paper number

    Args:
        value (object): decoded "paper" value
        count (int): papers sent
    Returns:
        Optional[int]: number, None when not a paper
    """
    text = str(value).strip().strip("[]")
    if not text.isdigit():
        return None
    number = int(text)
    return number if 1 <= number <= count else None


def parse_assignments(
    values: object, papers: List[MapPaper], theme_ids: Set[str]
) -> List[MapAssignment]:
    """
    Read which paper belongs to which themes (first answer per paper kept)

    Args:
        values (object): decoded "papers" value
        papers (List[MapPaper]): papers sent
        theme_ids (Set[str]): known themes
    Returns:
        List[MapAssignment]: papers with at least one known theme
    """
    assignments: Dict[str, MapAssignment] = {}
    for value in values if isinstance(values, list) else []:
        if not isinstance(value, dict):
            continue
        number = paper_number(value.get("paper"), len(papers))
        listed = value.get("themes")
        if number is None or not isinstance(listed, list):
            continue
        themes = [theme for theme in dict.fromkeys(map(str, listed)) if theme in theme_ids]
        path = papers[number - 1].path
        if themes and path not in assignments:
            assignments[path] = MapAssignment(path=path, themes=themes[:MAX_THEMES_PER_PAPER])
    return list(assignments.values())


def used_themes(themes: List[MapTheme], assignments: List[MapAssignment]) -> List[MapTheme]:
    """
    Drop themes holding no paper, directly or through a sub-theme

    Args:
        themes (List[MapTheme]): themes
        assignments (List[MapAssignment]): papers and their themes
    Returns:
        List[MapTheme]: themes worth drawing
    """
    used = {theme for assignment in assignments for theme in assignment.themes}
    parents = {theme.parent for theme in themes if theme.id in used and theme.parent}
    return [theme for theme in themes if theme.id in used | parents]


def parse_map(answer: str, papers: List[MapPaper]) -> Tuple[List[MapTheme], List[MapAssignment]]:
    """
    Read the themes and paper assignments of an LLM answer

    Args:
        answer (str): raw LLM answer
        papers (List[MapPaper]): papers sent
    Returns:
        Tuple[List[MapTheme], List[MapAssignment]]: themes, assignments
    Raises:
        MapError: when the answer holds no usable theme or assignment
    """
    decoded = parse_json_object(answer)
    themes = nest_themes(raw_themes(decoded.get("themes")))
    assignments = parse_assignments(
        decoded.get("papers"), papers, {theme.id for theme in themes}
    )
    if not assignments:
        raise MapError("The AI put no paper in any theme.")
    return used_themes(themes, assignments), assignments


def check_papers(papers: List[MapPaper]) -> None:
    """
    Refuse too few, too many, or repeated papers

    Args:
        papers (List[MapPaper]): papers
    Returns:
        None
    Raises:
        MapError: when the paper list cannot make a map
    """
    if len(papers) < MIN_MAP_PAPERS:
        raise MapError(f"A map needs at least {MIN_MAP_PAPERS} papers.")
    if len(papers) > MAX_MAP_PAPERS:
        raise MapError(f"A map holds at most {MAX_MAP_PAPERS} papers.")
    if len({paper.path for paper in papers}) != len(papers):
        raise MapError("The same paper is listed twice.")


def generate_map(
    papers: List[MapPaper], llm: LlmCall, summaries: SummaryLookup
) -> SemanticMap:
    """
    Ask the AI for the semantic map of the papers

    Args:
        papers (List[MapPaper]): library papers
        llm (LlmCall): prompt → answer
        summaries (SummaryLookup): path → stored summary
    Returns:
        SemanticMap: map, dated now
    Raises:
        MapError: when the papers or the answer are unusable, or the map too large to store
    """
    check_papers(papers)
    answer = llm(build_map_prompt(papers, summaries))
    logger.info("Semantic map answer: %s", answer)
    themes, assignments = parse_map(answer, papers)
    semantic_map = SemanticMap(
        generated_at=datetime.now(UTC).isoformat(timespec="seconds"),
        paths=[paper.path for paper in papers],
        themes=themes,
        papers=assignments,
    )
    serialize_map(semantic_map)
    return semantic_map


def serialize_map(semantic_map: SemanticMap) -> str:
    """
    Encode a map for the stockpile

    Args:
        semantic_map (SemanticMap): map
    Returns:
        str: compact JSON
    Raises:
        MapError: when the map is too large to store
    """
    encoded = semantic_map.json(separators=(",", ":"))
    if len(encoded.encode("utf-8")) > MAX_STORED_BYTES:
        raise MapError("The map is too large to store: use fewer papers.")
    return encoded


def save_map(semantic_map: SemanticMap) -> None:
    """
    Store the map (replaces the previous one)

    Args:
        semantic_map (SemanticMap): map
    Returns:
        None
    Raises:
        MapError: when the map is too large to store
    """
    encoded = serialize_map(semantic_map)
    db = get_db()
    try:
        db.merge(StockPile(key=STORE_KEY, value=encoded))
        db.commit()
    finally:
        db.close()


def decode_map(encoded: Optional[str]) -> Optional[SemanticMap]:
    """
    Decode a stored map

    Args:
        encoded (Optional[str]): stored JSON
    Returns:
        Optional[SemanticMap]: map, None when absent or unreadable
    """
    if not encoded:
        return None
    try:
        return SemanticMap.parse_raw(encoded)
    except (ValidationError, json.JSONDecodeError) as error:
        logger.warning("Stored semantic map unreadable: %s", error)
        return None


def load_map() -> Optional[SemanticMap]:
    """
    Read the stored map

    Returns:
        Optional[SemanticMap]: map, None when never generated
    """
    db = get_db()
    try:
        encoded = db.scalar(select(StockPile.value).where(StockPile.key == STORE_KEY))
        return decode_map(str(encoded) if encoded else None)
    finally:
        db.close()
