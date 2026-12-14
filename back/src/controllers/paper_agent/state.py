"""Live state of the AI paper searches: what the agent is doing, and the papers it proposed."""

import re
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field, replace
from typing import Dict, List, Literal, Optional

from controllers.assistant.generation_stats import AnswerTokens, GenerationMeter
from controllers.assistant.protocol import strip_tool_blocks

StepKind = Literal["thought", "tool", "note"]
StepStatus = Literal["running", "ok", "failed"]
RunPhase = Literal["running", "stopped", "failed"]

# Finished runs kept for a late reader (page reload); the oldest go first.
MAX_KEPT_RUNS = 8
# A run nobody has read for this long (page closed without saying so) stops itself.
ORPHAN_SECONDS = 20.0
STOPPED_BY_USER = "Stopped by you."
STOPPED_ORPHANED = "Stopped: the page was closed."
# Tool output remembered to check that proposed papers were really found.
MAX_SEEN_CHARS = 400_000
NOT_RUNNING = "not_running"
NON_WORD = re.compile(r"[^a-z0-9]+")


def normalize(text: str) -> str:
    """
    Lower-case a text and keep only letters and digits, single-spaced

    Args:
        text (str): text
    Returns:
        str: normalized text
    """
    return " ".join(NON_WORD.split(text.lower())).strip()


def doi_key(doi: str) -> str:
    """
    Bare lower-case DOI (no resolver prefix)

    Args:
        doi (str): DOI or DOI URL
    Returns:
        str: DOI, empty when none
    """
    bare = doi.strip().lower()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi:"):
        bare = bare.removeprefix(prefix)
    return bare


@dataclass
class AgentStep:
    """One line of the agent column: a thought, a tool call, or a note."""

    id: int
    kind: StepKind
    text: str = ""
    tool: str = ""
    status: StepStatus = "ok"
    detail: str = ""


def shown_step(step: AgentStep) -> Dict[str, object]:
    """
    Serialize a step, without the tool blocks a text-protocol model writes in its thoughts

    Args:
        step (AgentStep): step
    Returns:
        Dict[str, object]: step fields
    """
    fields = asdict(step)
    if step.kind == "thought":
        fields["text"] = strip_tool_blocks(step.text)
    return fields


@dataclass(frozen=True)
class Proposal:
    """A paper the agent proposes."""

    id: int
    title: str
    reason: str
    authors: str = ""
    year: str = ""
    venue: str = ""
    doi: str = ""
    url: str = ""
    pdf_url: str = ""
    abstract: str = ""
    relevance: int = 0
    found_with: str = ""


@dataclass
class SearchRun:
    """One AI paper search: its steps, proposals and phase."""

    id: str
    library_keys: frozenset[str]
    phase: RunPhase = "running"
    steps: List[AgentStep] = field(default_factory=list)
    proposals: List[Proposal] = field(default_factory=list)
    error: str = ""
    seen: str = ""
    started_at: float = field(default_factory=time.monotonic)
    last_read: float = field(default_factory=time.monotonic)
    stop_reason: str = STOPPED_BY_USER
    passes: int = 0
    meter: GenerationMeter = field(default_factory=GenerationMeter)
    cancel: threading.Event = field(default_factory=threading.Event)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def snapshot(self) -> Dict[str, object]:
        """
        Serializable state for the front

        Returns:
            Dict[str, object]: phase, steps, proposals, token use, error
        """
        usage = self.meter.stats().tokens
        with self.lock:
            return {
                "state": "running" if self.phase == "running" else NOT_RUNNING,
                "phase": self.phase,
                "steps": [shown_step(step) for step in self.steps],
                "proposals": [asdict(proposal) for proposal in self.proposals],
                "error": self.error,
                "passes": self.passes,
                "tokens": {"input": usage.input, "output": usage.output},
            }

    def restore(self, steps: List[AgentStep], proposals: List[Proposal], passes: int, tokens: AnswerTokens) -> None:
        """
        Take over what a crashed run did, to continue it (tool calls cut by the crash marked failed)

        Args:
            steps (List[AgentStep]): its steps
            proposals (List[Proposal]): its proposals
            passes (int): passes it finished
            tokens (AnswerTokens): tokens it used
        Returns:
            None
        """
        with self.lock:
            self.steps = [
                replace(step, id=index, status="failed" if step.status == "running" else step.status)
                for index, step in enumerate(steps, start=1)
            ]
            self.proposals = [replace(proposal, id=index) for index, proposal in enumerate(proposals, start=1)]
            self.passes = passes
        self.meter.add_usage(tokens)

    def end_pass(self) -> int:
        """
        Count a finished pass

        Returns:
            int: passes finished
        """
        with self.lock:
            self.passes += 1
            return self.passes

    def touch(self) -> None:
        """
        Record that a page still follows the run

        Returns:
            None
        """
        with self.lock:
            self.last_read = time.monotonic()

    def stop(self, reason: str = STOPPED_BY_USER) -> None:
        """
        Ask the run to stop, keeping the first reason given

        Args:
            reason (str): note shown once it stopped
        Returns:
            None
        """
        with self.lock:
            if not self.cancel.is_set():
                self.stop_reason = reason
            self.cancel.set()

    def stop_if_orphaned(self, now: float, limit: float = ORPHAN_SECONDS) -> bool:
        """
        Stop the run when no page read it for too long

        Args:
            now (float): monotonic time
            limit (float): seconds without a reader
        Returns:
            bool: True when it was stopped now
        """
        with self.lock:
            orphaned = now - self.last_read > limit
        if orphaned and not self.cancel.is_set():
            self.stop(STOPPED_ORPHANED)
            return True
        return False

    def stream_text(self, chunk: str) -> None:
        """
        Append streamed model text to the current thought (opening one when the last step is not)

        Args:
            chunk (str): text chunk
        Returns:
            None
        """
        if not chunk:
            return
        with self.lock:
            last = self.steps[-1] if self.steps else None
            if last is None or last.kind != "thought":
                last = AgentStep(len(self.steps) + 1, "thought")
                self.steps.append(last)
            last.text += chunk

    def start_tool(self, tool: str, detail: str) -> AgentStep:
        """
        Record a tool call that starts

        Args:
            tool (str): tool name
            detail (str): what it looks for
        Returns:
            AgentStep: running step
        """
        with self.lock:
            step = AgentStep(len(self.steps) + 1, "tool", tool=tool, status="running", detail=detail)
            self.steps.append(step)
            return step

    def end_tool(self, step: AgentStep, ok: bool, text: str) -> None:
        """
        Record the end of a tool call

        Args:
            step (AgentStep): its step
            ok (bool): succeeded
            text (str): short outcome
        Returns:
            None
        """
        with self.lock:
            step.status = "ok" if ok else "failed"
            step.text = text

    def note(self, text: str) -> None:
        """
        Add a note line (round limit, stop, error)

        Args:
            text (str): note
        Returns:
            None
        """
        with self.lock:
            self.steps.append(AgentStep(len(self.steps) + 1, "note", text=text))

    def remember(self, output: str) -> None:
        """
        Remember tool output, to check later proposals against it

        Args:
            output (str): tool result text
        Returns:
            None
        """
        with self.lock:
            self.seen = (self.seen + "\n" + output.lower())[-MAX_SEEN_CHARS:]

    def was_seen(self, title: str, doi: str, url: str) -> bool:
        """
        Tell whether a paper appeared in a tool result of this run (by DOI, URL or title)

        Args:
            title (str): title
            doi (str): DOI
            url (str): URL
        Returns:
            bool: True when found in a result
        """
        with self.lock:
            seen = self.seen
        if doi and doi_key(doi) in seen:
            return True
        if url and url.strip().lower() in seen:
            return True
        title_key = normalize(title)
        return bool(title_key) and title_key in normalize(seen)

    def is_known(self, title: str, doi: str) -> Optional[str]:
        """
        Tell whether a paper is in the library or already proposed

        Args:
            title (str): title
            doi (str): DOI
        Returns:
            Optional[str]: reason it is known, None when new
        """
        keys = {f"title:{normalize(title)}"} | ({f"doi:{doi_key(doi)}"} if doi else set())
        if keys & self.library_keys:
            return "already in the user's library"
        with self.lock:
            proposed = {f"title:{normalize(item.title)}" for item in self.proposals} | {
                f"doi:{doi_key(item.doi)}" for item in self.proposals if item.doi
            }
        return "already proposed" if keys & proposed else None

    def propose(self, proposal: Proposal) -> int:
        """
        Add a proposal, numbering it

        Args:
            proposal (Proposal): paper (its id is replaced)
        Returns:
            int: proposals so far
        """
        with self.lock:
            number = len(self.proposals) + 1
            self.proposals.append(Proposal(**{**asdict(proposal), "id": number}))
            return number

    def finish(self, phase: RunPhase, error: str = "") -> None:
        """
        Close the run

        Args:
            phase (RunPhase): final phase
            error (str): failure message
        Returns:
            None
        """
        with self.lock:
            self.phase, self.error = phase, error
            self.seen = ""

    def proposal_count(self) -> int:
        """
        Count the proposals so far

        Returns:
            int: proposals
        """
        with self.lock:
            return len(self.proposals)

    def proposed_titles(self) -> List[str]:
        """
        Titles of the proposals so far

        Returns:
            List[str]: titles, in order
        """
        with self.lock:
            return [proposal.title for proposal in self.proposals]

    def searches(self, tool_names: frozenset[str]) -> List[str]:
        """
        What the search calls of the run looked for, without repeats

        Args:
            tool_names (frozenset[str]): search tools
        Returns:
            List[str]: "tool: query" lines, in order
        """
        with self.lock:
            lines = [f"{step.tool}: {step.detail}" for step in self.steps if step.tool in tool_names and step.detail]
        return list(dict.fromkeys(lines))


class RunRegistry:
    """Runs by id, the last finished ones kept."""

    def __init__(self) -> None:
        """
        Create an empty registry

        Returns:
            None
        """
        self._runs: Dict[str, SearchRun] = {}
        self._lock = threading.Lock()

    def create(self, library_keys: frozenset[str]) -> SearchRun:
        """
        Start tracking a new run, forgetting the oldest finished ones

        Args:
            library_keys (frozenset[str]): `doi:`/`title:` keys of the library
        Returns:
            SearchRun: new run
        """
        run = SearchRun(uuid.uuid4().hex, library_keys)
        with self._lock:
            finished = [key for key, item in self._runs.items() if item.phase != "running"]
            for key in finished[: max(0, len(finished) - MAX_KEPT_RUNS + 1)]:
                del self._runs[key]
            self._runs[run.id] = run
        return run

    def get(self, run_id: str) -> Optional[SearchRun]:
        """
        Find a run

        Args:
            run_id (str): run id
        Returns:
            Optional[SearchRun]: run, None when unknown
        """
        with self._lock:
            return self._runs.get(run_id)


RUNS = RunRegistry()
