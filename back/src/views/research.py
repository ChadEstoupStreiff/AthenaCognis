"""Research routes: server-side PDF download, AI paper search rounds, semantic map of the library."""

import logging
from typing import Callable, List, Optional, TypeVar

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from starlette.responses import Response

from controllers.PaperFetcher import FetchError, fetch_pdf
from controllers.PaperQueryWriter import (
    MAX_CONTEXT_CHARS,
    SETTING_PREFIX,
    ContextKind,
    QueryError,
    write_queries,
)
from controllers.PaperSearchReview import (
    MAX_RUNS,
    MAX_TOP_PAPERS,
    QueryRun,
    Refinement,
    refine_queries,
    write_report,
)
from controllers.PaperSemanticMap import (
    MAX_MAP_PAPERS,
    MIN_MAP_PAPERS,
    MapPaper,
    SemanticMap,
    generate_map,
    load_map,
    routing_prefix,
    save_map,
)
from controllers.SummarizeManager import SummarizeManager
from tools.ai import request_llm

HTTP_BAD_GATEWAY = 502
HTTP_UNPROCESSABLE = 422

StepResult = TypeVar("StepResult")

router = APIRouter(prefix="/research", tags=["Research"])

logger = logging.getLogger(__name__)


@router.get("/fetch")
def fetch_paper(url: str) -> Response:
    """
    Download the PDF of a paper found online (the front then uploads it)

    Args:
        url (str): PDF or landing page URL
    Returns:
        Response: PDF bytes
    Raises:
        HTTPException: when no PDF can be downloaded
    """
    try:
        content = fetch_pdf(url)
    except FetchError as error:
        logger.warning("Paper fetch failed for %s: %s", url, error)
        raise HTTPException(status_code=error.status_code, detail=str(error)) from error
    return Response(content, media_type="application/pdf")


class AiQueriesRequest(BaseModel):
    """What the AI search is based on."""

    context: str = Field(min_length=1, max_length=MAX_CONTEXT_CHARS * 2)
    kind: ContextKind


class AiQueriesResponse(BaseModel):
    """OpenAlex queries written by the AI."""

    queries: list[str]


class AiRefineRequest(AiQueriesRequest):
    """Every query run so far, with what OpenAlex found."""

    runs: List[QueryRun] = Field(min_items=1, max_items=MAX_RUNS)


class AiReportRequest(AiRefineRequest):
    """Every query run, and what the search kept."""

    found: int = Field(ge=0)
    papers: List[str] = Field(default_factory=list, max_items=MAX_TOP_PAPERS)


class AiReportResponse(BaseModel):
    """Markdown feedback of the AI on its search."""

    report: str


class SemanticMapRequest(BaseModel):
    """Library papers to map."""

    papers: List[MapPaper] = Field(min_items=MIN_MAP_PAPERS, max_items=MAX_MAP_PAPERS)


def ask_research_llm(prompt: str) -> str:
    """
    Send a prompt to the model configured for the paper search

    Args:
        prompt (str): prompt
    Returns:
        str: answer
    """
    return str(request_llm(setting_prefix=SETTING_PREFIX, prompt=prompt)[2])


def ask_map_llm(prompt: str) -> str:
    """
    Send a prompt to the model configured for the semantic map

    Args:
        prompt (str): prompt
    Returns:
        str: answer
    """
    return str(request_llm(setting_prefix=routing_prefix(), prompt=prompt)[2])


def run_ai_step(step: Callable[[], StepResult]) -> StepResult:
    """
    Run one AI step of the paper search, mapping its failures to HTTP errors

    Args:
        step (Callable[[], StepResult]): AI call
    Returns:
        StepResult: step result
    Raises:
        HTTPException: 422 when the answer is unusable, 502 when the AI fails
    """
    try:
        return step()
    except QueryError as error:
        raise HTTPException(
            status_code=HTTP_UNPROCESSABLE, detail=str(error)
        ) from error
    except Exception as error:
        logger.exception("AI paper search failed")
        raise HTTPException(
            status_code=HTTP_BAD_GATEWAY, detail=f"AI request failed: {error}"
        ) from error


@router.post("/ai-queries")
def ai_queries(body: AiQueriesRequest) -> AiQueriesResponse:
    """
    Ask the paper-search AI for the first OpenAlex queries (the front runs them)

    Args:
        body (AiQueriesRequest): description or paper list
    Returns:
        AiQueriesResponse: queries
    Raises:
        HTTPException: when the AI fails or writes no usable query
    """
    queries = run_ai_step(lambda: write_queries(body.context, body.kind, ask_research_llm))
    return AiQueriesResponse(queries=queries)


@router.post("/ai-refine")
def ai_refine(body: AiRefineRequest) -> Refinement:
    """
    Let the paper-search AI judge the results so far and write the next round

    Args:
        body (AiRefineRequest): context and every query run
    Returns:
        Refinement: queries to discard, next queries, or done
    Raises:
        HTTPException: when the AI fails or answers no decision
    """
    return run_ai_step(
        lambda: refine_queries(body.context, body.kind, body.runs, ask_research_llm)
    )


@router.post("/ai-report")
def ai_report(body: AiReportRequest) -> AiReportResponse:
    """
    Ask the paper-search AI for a Markdown feedback of its search

    Args:
        body (AiReportRequest): context, every query run and the kept papers
    Returns:
        AiReportResponse: Markdown feedback
    Raises:
        HTTPException: when the AI fails or writes nothing
    """
    report = run_ai_step(
        lambda: write_report(
            body.context, body.kind, body.runs, body.found, body.papers, ask_research_llm
        )
    )
    return AiReportResponse(report=report)


@router.get("/semantic-map")
def get_semantic_map() -> Optional[SemanticMap]:
    """
    Read the last semantic map of the library

    Returns:
        Optional[SemanticMap]: map, null when never generated
    """
    return load_map()


@router.post("/semantic-map")
def create_semantic_map(body: SemanticMapRequest) -> SemanticMap:
    """
    Let the AI build the semantic map of the papers, then store it (replaces the previous one)

    Args:
        body (SemanticMapRequest): library papers
    Returns:
        SemanticMap: new map
    Raises:
        HTTPException: when the AI fails, answers no usable map, or the map is too large to store
    """
    semantic_map = run_ai_step(
        lambda: generate_map(body.papers, ask_map_llm, SummarizeManager.get)
    )
    save_map(semantic_map)
    return semantic_map
