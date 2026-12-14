"""Research routes: server-side PDF download, live AI paper search, semantic map of the library."""

import logging
from typing import Callable, Dict, List, Literal, Optional, TypeVar

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from starlette.responses import Response

from controllers.assistant.generation_stats import AnswerTokens
from controllers.assistant.run_events import run_events
from controllers.paper_agent import runner
from controllers.paper_agent.runner import (
    MAX_CONTEXT_CHARS,
    LibraryPaper,
    Resume,
    SearchRequest,
)
from controllers.paper_agent.state import (
    NOT_RUNNING,
    RUNS,
    AgentStep,
    Proposal,
    SearchRun,
)
from controllers.PaperFetcher import FetchError, fetch_pdf
from controllers.PaperSemanticMap import (
    MAX_MAP_PAPERS,
    MIN_MAP_PAPERS,
    MapError,
    MapPaper,
    SemanticMap,
    generate_map,
    load_map,
    routing_prefix,
    save_map,
)
from controllers.SummarizeManager import SummarizeManager
from tools.ai import request_llm

HTTP_NOT_FOUND = 404
HTTP_BAD_GATEWAY = 502
HTTP_UNPROCESSABLE = 422
MAX_LIBRARY_PAPERS = 5000
DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"
MAX_STEP_CHARS = 100_000
MAX_SHORT_CHARS = 2000
MAX_YEAR_CHARS = 10
MAX_RELEVANCE = 5
MAX_RESUME_ITEMS = 20_000
SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}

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


class LibraryPaperBody(BaseModel):
    """A library paper, kept out of the proposals."""

    title: str = Field(default="", max_length=1000)
    doi: str = Field(default="", max_length=300)


class StepBody(BaseModel):
    """A step of a crashed run, as the page shows it."""

    kind: Literal["thought", "tool", "note"]
    text: str = Field(default="", max_length=MAX_STEP_CHARS)
    tool: str = Field(default="", max_length=MAX_SHORT_CHARS)
    status: Literal["running", "ok", "failed"] = "ok"
    detail: str = Field(default="", max_length=MAX_SHORT_CHARS)

    def to_step(self) -> AgentStep:
        """
        Build the run step

        Returns:
            AgentStep: step (numbered when restored)
        """
        return AgentStep(0, self.kind, self.text, self.tool, self.status, self.detail)


class ProposalBody(BaseModel):
    """A proposal of a crashed run."""

    title: str = Field(min_length=1, max_length=MAX_SHORT_CHARS)
    reason: str = Field(default="", max_length=MAX_STEP_CHARS)
    authors: str = Field(default="", max_length=MAX_SHORT_CHARS)
    year: str = Field(default="", max_length=MAX_YEAR_CHARS)
    venue: str = Field(default="", max_length=MAX_SHORT_CHARS)
    doi: str = Field(default="", max_length=MAX_SHORT_CHARS)
    url: str = Field(default="", max_length=MAX_SHORT_CHARS)
    pdf_url: str = Field(default="", max_length=MAX_SHORT_CHARS)
    abstract: str = Field(default="", max_length=MAX_STEP_CHARS)
    relevance: int = Field(default=0, ge=0, le=MAX_RELEVANCE)
    found_with: str = Field(default="", max_length=MAX_SHORT_CHARS)

    def to_proposal(self) -> Proposal:
        """
        Build the run proposal

        Returns:
            Proposal: proposal (numbered when restored)
        """
        return Proposal(id=0, **self.dict())


class TokensBody(BaseModel):
    """Tokens a crashed run used."""

    input: int = Field(default=0, ge=0)
    output: int = Field(default=0, ge=0)


class ResumeBody(BaseModel):
    """What a crashed run did, to continue it."""

    steps: List[StepBody] = Field(default_factory=list, max_items=MAX_RESUME_ITEMS)
    proposals: List[ProposalBody] = Field(default_factory=list, max_items=MAX_RESUME_ITEMS)
    passes: int = Field(default=0, ge=0)
    tokens: TokensBody = Field(default_factory=TokensBody)

    def to_resume(self) -> Resume:
        """
        Build the runner resume

        Returns:
            Resume: steps, proposals, passes and tokens
        """
        return Resume(
            [step.to_step() for step in self.steps],
            [proposal.to_proposal() for proposal in self.proposals],
            self.passes,
            AnswerTokens(input=self.tokens.input, output=self.tokens.output),
        )


class LiveSearchRequest(BaseModel):
    """What the live AI search looks for (with resume: continue a crashed search)."""

    context: str = Field(min_length=1, max_length=MAX_CONTEXT_CHARS * 2)
    kind: Literal["description", "papers"]
    date_from: str = Field(regex=DATE_PATTERN)
    date_to: str = Field(regex=DATE_PATTERN)
    use_web: bool = True
    library: List[LibraryPaperBody] = Field(default_factory=list, max_items=MAX_LIBRARY_PAPERS)
    resume: Optional[ResumeBody] = None


class LiveSearchStarted(BaseModel):
    """Id of a started live search."""

    run_id: str


def find_run(run_id: str) -> SearchRun:
    """
    Find a live search

    Args:
        run_id (str): run id
    Returns:
        SearchRun: run
    Raises:
        HTTPException: 404 when unknown (finished long ago, or backend restarted)
    """
    run = RUNS.get(run_id)
    if run is None:
        raise HTTPException(status_code=HTTP_NOT_FOUND, detail="This AI search is not known anymore.")
    return run


def followed(run: SearchRun) -> Dict[str, object]:
    """
    Read the state of a run for its event stream, recording that a page still follows it

    Args:
        run (SearchRun): run
    Returns:
        Dict[str, object]: state
    """
    run.touch()
    return run.snapshot()


@router.post("/live")
def start_live_search(body: LiveSearchRequest) -> LiveSearchStarted:
    """
    Start a live AI paper search in the background, or continue a crashed one

    Args:
        body (LiveSearchRequest): context, period, web switch, library, and what a crashed run did
    Returns:
        LiveSearchStarted: run id, to follow its events
    """
    request = SearchRequest(body.context, body.kind, body.date_from, body.date_to, body.use_web)
    library = [LibraryPaper(paper.title, paper.doi) for paper in body.library]
    resume = None if body.resume is None else body.resume.to_resume()
    return LiveSearchStarted(run_id=runner.start(request, library, resume).id)


@router.get("/live/{run_id}")
def live_search_state(run_id: str) -> Dict[str, object]:
    """
    Read the current state of a live search (fallback when events cannot stream)

    Args:
        run_id (str): run id
    Returns:
        Dict[str, object]: steps, proposals, phase
    """
    run = find_run(run_id)
    run.touch()
    return run.snapshot()


@router.get("/live/{run_id}/events")
def live_search_events(run_id: str) -> StreamingResponse:
    """
    Stream the state of a live search as server-sent events, until it ends

    Args:
        run_id (str): run id
    Returns:
        StreamingResponse: text/event-stream ending after the final state
    """
    run = find_run(run_id)
    return StreamingResponse(run_events(lambda: followed(run)), media_type="text/event-stream", headers=SSE_HEADERS)


@router.post("/live/{run_id}/stop")
def stop_live_search(run_id: str) -> Dict[str, str]:
    """
    Stop a live search (it searches until stopped; the page also calls it when closed)

    Args:
        run_id (str): run id
    Returns:
        Dict[str, str]: confirmation
    """
    find_run(run_id).stop()
    return {"state": NOT_RUNNING}


class SemanticMapRequest(BaseModel):
    """Library papers to map."""

    papers: List[MapPaper] = Field(min_items=MIN_MAP_PAPERS, max_items=MAX_MAP_PAPERS)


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
    Run one AI step, mapping its failures to HTTP errors

    Args:
        step (Callable[[], StepResult]): AI call
    Returns:
        StepResult: step result
    Raises:
        HTTPException: 422 when the answer is unusable, 502 when the AI fails
    """
    try:
        return step()
    except MapError as error:
        raise HTTPException(status_code=HTTP_UNPROCESSABLE, detail=str(error)) from error
    except Exception as error:
        logger.exception("AI research step failed")
        raise HTTPException(status_code=HTTP_BAD_GATEWAY, detail=f"AI request failed: {error}") from error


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
