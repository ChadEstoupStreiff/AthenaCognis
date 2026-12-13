"""AI paper search, first round: ask the configured LLM for OpenAlex search queries."""

import json
import logging
import re
from collections.abc import Callable
from typing import Literal

from tools.prompts import get_prompt, render

SETTING_PREFIX = "research"
MAX_CONTEXT_CHARS = 12_000
MAX_QUERIES = 6
MAX_QUERY_CHARS = 400
JSON_ARRAY = re.compile(r"\[.*\]", re.DOTALL)

ContextKind = Literal["description", "papers"]
LlmCall = Callable[[str], str]

CONTEXT_INTRO_KEYS: dict[ContextKind, str] = {
    "description": "research.intro_description",
    "papers": "research.intro_papers",
}

logger = logging.getLogger(__name__)


class QueryError(Exception):
    """The LLM gave no usable query."""


def check_context(context: str) -> None:
    """
    Refuse an empty research context

    Args:
        context (str): description or paper list
    Returns:
        None
    Raises:
        QueryError: when the context is blank
    """
    if not context.strip():
        raise QueryError("Nothing to base the AI search on.")


def prompt_context(context: str, kind: ContextKind) -> dict[str, str]:
    """
    Build the placeholders every research prompt shares

    Args:
        context (str): description or paper list
        kind (ContextKind): what the context is
    Returns:
        dict[str, str]: intro, context (truncated) and query syntax
    """
    return {
        "intro": get_prompt(CONTEXT_INTRO_KEYS[kind]),
        "context": context.strip()[:MAX_CONTEXT_CHARS],
        "syntax": get_prompt("research.syntax"),
    }


def build_prompt(context: str, kind: ContextKind) -> str:
    """
    Build the query-writing prompt

    Args:
        context (str): description or paper list
        kind (ContextKind): what the context is
    Returns:
        str: prompt
    """
    return render(
        "research.queries", **prompt_context(context, kind), max_queries=MAX_QUERIES
    )


def clean_queries(values: list[object]) -> list[str]:
    """
    Keep the usable queries of a JSON list: strings, whitespace collapsed, deduplicated, capped

    Args:
        values (list[object]): decoded JSON values
    Returns:
        list[str]: queries, at most MAX_QUERIES (may be empty)
    """
    queries = [
        " ".join(value.split())[:MAX_QUERY_CHARS]
        for value in values
        if isinstance(value, str) and value.strip()
    ]
    return list(dict.fromkeys(queries))[:MAX_QUERIES]


def parse_queries(answer: str) -> list[str]:
    """
    Extract the queries of an LLM answer (first JSON array of strings)

    Args:
        answer (str): raw LLM answer
    Returns:
        list[str]: unique non-empty queries, at most MAX_QUERIES
    Raises:
        QueryError: when the answer holds no JSON array of strings
    """
    match = JSON_ARRAY.search(answer)
    if match is None:
        raise QueryError("The AI answer holds no query list.")
    try:
        values = json.loads(match.group(0))
    except json.JSONDecodeError as error:
        raise QueryError("The AI answer is not valid JSON.") from error
    if not isinstance(values, list):
        raise QueryError("The AI answer is not a list.")
    unique = clean_queries(values)
    if not unique:
        raise QueryError("The AI wrote no query.")
    return unique


def write_queries(context: str, kind: ContextKind, llm: LlmCall) -> list[str]:
    """
    Ask the LLM for OpenAlex queries matching a research context

    Args:
        context (str): description or paper list
        kind (ContextKind): what the context is
        llm (LlmCall): prompt → answer
    Returns:
        list[str]: queries
    Raises:
        QueryError: when the context is empty or the answer unusable
    """
    check_context(context)
    answer = llm(build_prompt(context, kind))
    logger.info("AI paper search answer: %s", answer)
    return parse_queries(answer)
