"""AI paper search, later rounds: judge OpenAlex results, refine the queries, report in Markdown."""

import json
import logging
import re
from typing import Dict, List, Optional, Set

from pydantic import BaseModel, Field, validator

from controllers.PaperQueryWriter import (
    MAX_QUERIES,
    MAX_QUERY_CHARS,
    ContextKind,
    LlmCall,
    QueryError,
    check_context,
    clean_queries,
    prompt_context,
)
from tools.prompts import render

MAX_ROUNDS = 3
MAX_RUNS = MAX_ROUNDS * MAX_QUERIES
MAX_SAMPLE_TITLES = 6
MAX_TOP_PAPERS = 15
MAX_TITLE_CHARS = 300
BROAD_HITS = 2000
JSON_OBJECT = re.compile(r"\{.*\}", re.DOTALL)
CODE_FENCE = re.compile(r"^```[a-z]*\s*\n(.*?)\n?```$", re.DOTALL)

logger = logging.getLogger(__name__)


def clip_title(title: str) -> str:
    """
    Collapse the whitespace of a paper title and cap its length

    Args:
        title (str): title
    Returns:
        str: clean title
    """
    return " ".join(title.split())[:MAX_TITLE_CHARS]


class QueryRun(BaseModel):
    """One AI query run on OpenAlex, as the front saw it."""

    number: int = Field(ge=1, le=MAX_RUNS)
    round: int = Field(ge=1, le=MAX_ROUNDS)
    query: str = Field(min_length=1, max_length=MAX_QUERY_CHARS)
    total: Optional[int] = Field(default=None, ge=0, description="Hits; None = rejected")
    titles: List[str] = Field(default_factory=list, max_items=MAX_SAMPLE_TITLES)
    discarded: bool = False

    @validator("titles", each_item=True)
    def clip_titles(cls, title: str) -> str:
        """
        Clean each sample title

        Args:
            title (str): title
        Returns:
            str: clean title
        """
        return clip_title(title)


class Refinement(BaseModel):
    """Next step decided by the AI after a round."""

    done: bool
    discard: List[int] = Field(default_factory=list)
    queries: List[str] = Field(default_factory=list)


def check_inputs(context: str, runs: List[QueryRun]) -> None:
    """
    Refuse a review without context or without any query run

    Args:
        context (str): description or paper list
        runs (List[QueryRun]): queries run so far
    Returns:
        None
    Raises:
        QueryError: when the context is blank or nothing ran
    """
    check_context(context)
    if not runs:
        raise QueryError("No query ran yet.")


def rounds_done(runs: List[QueryRun]) -> int:
    """
    Count the rounds already run

    Args:
        runs (List[QueryRun]): queries run
    Returns:
        int: last round number, 0 when nothing ran
    """
    return max((run.round for run in runs), default=0)


def format_run(run: QueryRun) -> str:
    """
    Describe one query run for the LLM

    Args:
        run (QueryRun): query run
    Returns:
        str: query, hit count and sample titles
    """
    status = " [discarded]" if run.discarded else ""
    lines = [f"Query {run.number} (round {run.round}){status}: {run.query}"]
    if run.total is None:
        lines.append("OpenAlex rejected this query (syntax error).")
        return "\n".join(lines)
    lines.append(f"OpenAlex hits: {run.total}")
    lines.extend(f"- {title}" for title in run.titles)
    return "\n".join(lines)


def format_runs(runs: List[QueryRun]) -> str:
    """
    Describe every query run for the LLM

    Args:
        runs (List[QueryRun]): queries run
    Returns:
        str: one block per query
    """
    return "\n\n".join(format_run(run) for run in runs)


def build_refine_prompt(context: str, kind: ContextKind, runs: List[QueryRun]) -> str:
    """
    Build the prompt judging a round and asking for the next one

    Args:
        context (str): description or paper list
        kind (ContextKind): what the context is
        runs (List[QueryRun]): queries run so far
    Returns:
        str: prompt
    """
    return render(
        "research.refine",
        **prompt_context(context, kind),
        results=format_runs(runs),
        round=rounds_done(runs),
        max_rounds=MAX_ROUNDS,
        max_queries=MAX_QUERIES,
        broad_hits=BROAD_HITS,
    )


def parse_json_object(answer: str) -> Dict[str, object]:
    """
    Extract the first JSON object of an LLM answer

    Args:
        answer (str): raw LLM answer
    Returns:
        Dict[str, object]: decoded object
    Raises:
        QueryError: when the answer holds no JSON object
    """
    match = JSON_OBJECT.search(answer)
    if match is None:
        raise QueryError("The AI answer holds no JSON object.")
    try:
        value = json.loads(match.group(0))
    except json.JSONDecodeError as error:
        raise QueryError("The AI answer is not valid JSON.") from error
    if not isinstance(value, dict):
        raise QueryError("The AI answer is not a JSON object.")
    return value


def query_key(query: str) -> str:
    """
    Normalize a query to spot repeats

    Args:
        query (str): query
    Returns:
        str: lowercase query, whitespace collapsed
    """
    return " ".join(query.lower().split())


def discard_numbers(values: object, runs: List[QueryRun]) -> List[int]:
    """
    Keep the discard numbers naming a query still kept

    Args:
        values (object): decoded "discard" value
        runs (List[QueryRun]): queries run so far
    Returns:
        List[int]: query numbers to discard, sorted
    """
    if not isinstance(values, list):
        return []
    kept: Set[int] = {run.number for run in runs if not run.discarded}
    numbers = {int(value) for value in values if str(value).strip().isdigit()}
    return sorted(numbers & kept)


def new_queries(values: object, runs: List[QueryRun]) -> List[str]:
    """
    Keep the proposed queries never run before

    Args:
        values (object): decoded "queries" value
        runs (List[QueryRun]): queries run so far
    Returns:
        List[str]: new queries, at most MAX_QUERIES
    """
    if not isinstance(values, list):
        return []
    seen = {query_key(run.query) for run in runs}
    return [query for query in clean_queries(values) if query_key(query) not in seen]


def parse_refinement(answer: str, runs: List[QueryRun]) -> Refinement:
    """
    Read the AI decision after a round (done once no new query remains)

    Args:
        answer (str): raw LLM answer
        runs (List[QueryRun]): queries run so far
    Returns:
        Refinement: discards and next queries
    Raises:
        QueryError: when the answer holds no JSON object
    """
    decision = parse_json_object(answer)
    discard = discard_numbers(decision.get("discard"), runs)
    queries = [] if decision.get("done") is True else new_queries(decision.get("queries"), runs)
    return Refinement(done=not queries, discard=discard, queries=queries)


def refine_queries(
    context: str, kind: ContextKind, runs: List[QueryRun], llm: LlmCall
) -> Refinement:
    """
    Let the AI judge the results so far and write the next round, until MAX_ROUNDS

    Args:
        context (str): description or paper list
        kind (ContextKind): what the context is
        runs (List[QueryRun]): queries run so far
        llm (LlmCall): prompt → answer
    Returns:
        Refinement: discards and next queries (done at the round limit)
    Raises:
        QueryError: when the context is empty, nothing ran, or the answer is unusable
    """
    check_inputs(context, runs)
    if rounds_done(runs) >= MAX_ROUNDS:
        return Refinement(done=True)
    answer = llm(build_refine_prompt(context, kind, runs))
    logger.info("AI paper search refinement: %s", answer)
    return parse_refinement(answer, runs)


def build_report_prompt(
    context: str, kind: ContextKind, runs: List[QueryRun], found: int, papers: List[str]
) -> str:
    """
    Build the prompt asking for the Markdown feedback of a search

    Args:
        context (str): description or paper list
        kind (ContextKind): what the context is
        runs (List[QueryRun]): every query run
        found (int): papers kept, not in the library
        papers (List[str]): titles of the top kept papers
    Returns:
        str: prompt
    """
    titles = [clip_title(title) for title in papers[:MAX_TOP_PAPERS]]
    return render(
        "research.report",
        **prompt_context(context, kind),
        results=format_runs(runs),
        rounds=rounds_done(runs),
        found=found,
        papers="\n".join(f"- {title}" for title in titles) or "(none)",
    )


def parse_report(answer: str) -> str:
    """
    Clean the Markdown feedback (code fence around the whole answer removed)

    Args:
        answer (str): raw LLM answer
    Returns:
        str: Markdown
    Raises:
        QueryError: when the answer is empty
    """
    text = answer.strip()
    fenced = CODE_FENCE.match(text)
    report = (fenced.group(1) if fenced else text).strip()
    if not report:
        raise QueryError("The AI wrote no feedback.")
    return report


def write_report(
    context: str,
    kind: ContextKind,
    runs: List[QueryRun],
    found: int,
    papers: List[str],
    llm: LlmCall,
) -> str:
    """
    Ask the AI for a Markdown feedback of the search it ran

    Args:
        context (str): description or paper list
        kind (ContextKind): what the context is
        runs (List[QueryRun]): every query run
        found (int): papers kept, not in the library
        papers (List[str]): titles of the top kept papers
        llm (LlmCall): prompt → answer
    Returns:
        str: Markdown feedback
    Raises:
        QueryError: when the context is empty, nothing ran, or the answer is empty
    """
    check_inputs(context, runs)
    return parse_report(llm(build_report_prompt(context, kind, runs, found, papers)))
