"""Run one live paper search: the agent loop in a background thread, its progress written to the run."""

import logging
import threading
import time
from dataclasses import dataclass
from datetime import date
from typing import Dict, List, Literal, Optional

from controllers.assistant.generation_stats import AnswerTokens
from controllers.assistant.loop import LoopHooks, Message, run_tool_loop, text_message
from controllers.assistant.model_call import ModelCaller
from controllers.assistant.registry import Tool
from controllers.paper_agent.state import (
    RUNS,
    AgentStep,
    Proposal,
    SearchRun,
    doi_key,
    normalize,
)
from controllers.paper_agent.tools import SEARCH_TOOL_NAMES, search_tools
from tools.prompts import get_prompt, render

SETTING_PREFIX = "research"
MAX_CONTEXT_CHARS = 12_000
# Tool rounds of one pass; the next pass starts from a fresh context (bounded prompt size).
MAX_PASS_ROUNDS = 30
# Earlier searches and proposals listed to a new pass.
MAX_LISTED_SEARCHES = 120
MAX_LISTED_PAPERS = 200
START_MESSAGE = "Start the search."
WATCH_SECONDS = 2.0
CONTINUED_FIRST_PASS = 2
CONTINUED_NOTE = "Continuing where the search stopped…"

ContextKind = Literal["description", "papers"]
CONTEXT_INTRO_KEYS: Dict[ContextKind, str] = {
    "description": "research.intro_description",
    "papers": "research.intro_papers",
}

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class LibraryPaper:
    """A library paper, to keep out of the proposals."""

    title: str
    doi: str = ""


@dataclass(frozen=True)
class SearchRequest:
    """What to look for."""

    context: str
    kind: ContextKind
    date_from: str
    date_to: str
    use_web: bool


@dataclass(frozen=True)
class Resume:
    """What a crashed run did, to continue it."""

    steps: List[AgentStep]
    proposals: List[Proposal]
    passes: int
    tokens: AnswerTokens


def library_keys(papers: List[LibraryPaper]) -> frozenset[str]:
    """
    `title:` and `doi:` keys of the library papers

    Args:
        papers (List[LibraryPaper]): library
    Returns:
        frozenset[str]: keys
    """
    titles = {f"title:{normalize(paper.title)}" for paper in papers if normalize(paper.title)}
    dois = {f"doi:{doi_key(paper.doi)}" for paper in papers if paper.doi.strip()}
    return frozenset(titles | dois)


def system_prompt(request: SearchRequest) -> str:
    """
    Build the agent instructions for a request

    Args:
        request (SearchRequest): request
    Returns:
        str: system prompt
    """
    web = get_prompt("research.live_web_on" if request.use_web else "research.live_web_off")
    return render(
        "research.live_search",
        intro=get_prompt(CONTEXT_INTRO_KEYS[request.kind]),
        context=request.context.strip()[:MAX_CONTEXT_CHARS],
        date_from=request.date_from,
        date_to=request.date_to,
        web=web,
        today=date.today().isoformat(),
    )


def pass_messages(run: SearchRun, request: SearchRequest, number: int) -> List[Message]:
    """
    Fresh conversation of one pass: instructions, then what earlier passes already did

    Args:
        run (SearchRun): run
        request (SearchRequest): request
        number (int): pass number (1-based)
    Returns:
        List[Message]: system and user messages
    """
    system = text_message("system", system_prompt(request))
    if number == 1:
        return [system, text_message("user", START_MESSAGE)]
    searches = run.searches(SEARCH_TOOL_NAMES)[-MAX_LISTED_SEARCHES:]
    titles = run.proposed_titles()[-MAX_LISTED_PAPERS:]
    follow_up = render(
        "research.live_continue",
        number=number,
        searches="\n".join(f"- {line}" for line in searches) or "(none)",
        papers="\n".join(f"- {title}" for title in titles) or "(none yet)",
    )
    return [system, text_message("user", follow_up)]


def run_pass(run: SearchRun, request: SearchRequest, tools: Dict[str, Tool], number: int) -> None:
    """
    Run one pass of the agent loop, until the model ends its answer or the pass round limit

    Args:
        run (SearchRun): run
        request (SearchRequest): request
        tools (Dict[str, Tool]): tools of the run
        number (int): pass number (1-based)
    Returns:
        None
    """
    caller = ModelCaller(
        tools,
        (),
        None,
        run.meter,
        run.stream_text,
        run.cancel,
        run.stream_text,
        setting_prefix=SETTING_PREFIX,
    )
    hooks = LoopHooks(generate=caller, cancelled=run.cancel.is_set)
    run_tool_loop(caller.prepare(pass_messages(run, request, number)), tools, MAX_PASS_ROUNDS, hooks)


def search_until_stopped(run: SearchRun, request: SearchRequest, resumed: bool) -> None:
    """
    Chain passes, each in a fresh context, until the user stops the search

    Args:
        run (SearchRun): run
        request (SearchRequest): request
        resumed (bool): continues a crashed run (its first pass starts from what was done)
    Returns:
        None
    """
    tools = search_tools(run, request.use_web)
    # A continued run starts with the follow-up prompt, which lists the searches and papers so far.
    number = max(CONTINUED_FIRST_PASS, run.passes + 1) if resumed else 1
    while not run.cancel.is_set():
        run_pass(run, request, tools, number)
        done = run.end_pass()
        number += 1
        if not run.cancel.is_set():
            run.note(f"Pass {done} done: looking for new angles…")


def work(run: SearchRun, request: SearchRequest, resumed: bool = False) -> None:
    """
    Search until stopped, recording how it ended (thread body)

    Args:
        run (SearchRun): run
        request (SearchRequest): request
        resumed (bool): continues a crashed run
    Returns:
        None
    """
    try:
        search_until_stopped(run, request, resumed)
    except Exception as error:
        logger.exception("Live paper search %s failed", run.id)
        run.finish("failed", error=f"The AI search failed: {error}")
        return
    run.note(run.stop_reason)
    run.finish("stopped")


def watch(run: SearchRun) -> None:
    """
    Stop the run once no page follows it anymore (thread body, ends with the run)

    Args:
        run (SearchRun): run
    Returns:
        None
    """
    while not run.cancel.wait(WATCH_SECONDS):
        if run.stop_if_orphaned(time.monotonic()):
            logger.info("Live paper search %s stopped: no page follows it", run.id)


def start(request: SearchRequest, library: List[LibraryPaper], resume: Optional[Resume] = None) -> SearchRun:
    """
    Start a live search in the background, or continue a crashed one from what it did

    Args:
        request (SearchRequest): request
        library (List[LibraryPaper]): library papers, kept out of the proposals
        resume (Optional[Resume]): what the crashed run did, None for a new search
    Returns:
        SearchRun: started run
    """
    run = RUNS.create(library_keys(library))
    if resume is not None:
        run.restore(resume.steps, resume.proposals, resume.passes, resume.tokens)
        run.note(CONTINUED_NOTE)
    worker = threading.Thread(target=work, args=(run, request, resume is not None), name=f"paper-search-{run.id}")
    worker.daemon = True
    worker.start()
    threading.Thread(target=watch, args=(run,), name=f"paper-search-watch-{run.id}", daemon=True).start()
    return run
