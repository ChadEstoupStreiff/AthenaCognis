import threading
from typing import Dict, List

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from controllers.assistant.generation_stats import AnswerTokens
from controllers.assistant.registry import ToolArgs, ToolError, execute
from controllers.paper_agent import runner, tools
from controllers.paper_agent.runner import (
    LibraryPaper,
    SearchRequest,
    library_keys,
    pass_messages,
    system_prompt,
)
from controllers.paper_agent.state import (
    ORPHAN_SECONDS,
    STOPPED_ORPHANED,
    Proposal,
    RunRegistry,
    SearchRun,
)
from controllers.paper_agent.tools import parse_arxiv_feed, search_tools

ARXIV_FEED = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <id>http://arxiv.org/abs/2401.00001v1</id>
    <published>2024-01-02T00:00:00Z</published>
    <title>Diffusion   MRI
      of fixed tissue</title>
    <summary>We image fixed brains.</summary>
    <author><name>A. One</name></author>
    <author><name>B. Two</name></author>
    <link title="pdf" href="http://arxiv.org/pdf/2401.00001v1"/>
  </entry>
</feed>"""
SEEN_RESULT = '[{"title": "Ex vivo MRI of the human brain", "doi": "https://doi.org/10.1/abc"}]'


def new_run(library: frozenset[str] = frozenset()) -> SearchRun:
    """
    Build a run outside the registry

    Args:
        library (frozenset[str]): library keys
    Returns:
        SearchRun: run
    """
    return SearchRun("run", library)


def propose(run: SearchRun, **fields: object) -> str:
    """
    Call the propose_paper tool of a run

    Args:
        run (SearchRun): run
        **fields (object): tool arguments
    Returns:
        str: tool result
    """
    return str(tools.propose_handler(run)(ToolArgs({"reason": "matches", **fields})))


def test_parse_arxiv_feed_reads_entries() -> None:
    """
    Read title, authors, year, links and abstract of an arXiv entry

    Returns:
        None
    """
    rows = parse_arxiv_feed(ARXIV_FEED)
    assert rows == [
        {
            "title": "Diffusion MRI of fixed tissue",
            "authors": ["A. One", "B. Two"],
            "year": "2024",
            "url": "http://arxiv.org/abs/2401.00001v1",
            "pdf": "http://arxiv.org/pdf/2401.00001v1",
            "abstract": "We image fixed brains.",
        }
    ]


def test_parse_arxiv_feed_rejects_non_xml() -> None:
    """
    Fail with ToolError on a non-XML answer

    Returns:
        None
    """
    with pytest.raises(ToolError):
        parse_arxiv_feed("<html")


def test_propose_refuses_papers_never_found() -> None:
    """
    Refuse a paper that appeared in no tool result (invented from memory)

    Returns:
        None
    """
    run = new_run()
    run.remember(SEEN_RESULT)
    with pytest.raises(ToolError, match="not in any search result"):
        propose(run, title="A paper nobody found")
    assert run.proposals == []


def test_propose_accepts_found_paper_by_title_or_doi() -> None:
    """
    Accept a found paper (title punctuation and DOI prefix ignored), numbering it

    Returns:
        None
    """
    run = new_run()
    run.remember(SEEN_RESULT)
    assert "#1" in propose(run, title="Ex-vivo MRI of the human brain!")
    assert "#2" in propose(run, title="Other title", doi="10.1/ABC")
    assert [item.id for item in run.proposals] == [1, 2]


def test_propose_refuses_library_and_repeated_papers() -> None:
    """
    Refuse a paper of the library, and a paper already proposed

    Returns:
        None
    """
    run = new_run(library=library_keys([LibraryPaper("Ex vivo MRI of the human brain")]))
    run.remember(SEEN_RESULT + " second paper")
    with pytest.raises(ToolError, match="library"):
        propose(run, title="Ex vivo MRI of the human brain")
    propose(run, title="Second paper")
    with pytest.raises(ToolError, match="already proposed"):
        propose(run, title="second   PAPER")


def test_propose_clamps_relevance_and_asks_to_continue() -> None:
    """
    Keep relevance in 1..5 and tell the agent to keep searching (no paper count to reach)

    Returns:
        None
    """
    run = new_run()
    run.remember(SEEN_RESULT)
    assert "Keep searching" in propose(run, title="Ex vivo MRI of the human brain", relevance=9)
    assert run.proposals[0].relevance == 5


def test_recorded_tools_log_steps_and_remember_results(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Log each call as a step, remember its output, and log failures too

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    run = new_run()
    monkeypatch.setattr(tools, "search_arxiv", lambda args: [])
    available = search_tools(run, use_web=False)
    assert set(available) == {"search_papers", "search_arxiv", "propose_paper"}
    outcome = execute(available, "propose_paper", {"title": "Unknown", "reason": "r"})
    assert not outcome.ok
    step = run.snapshot()["steps"][0]  # type: ignore[index]
    assert step["tool"] == "propose_paper" and step["status"] == "failed" and step["detail"] == "Unknown"


def test_stream_text_groups_thoughts_between_tool_calls() -> None:
    """
    Group streamed text into one thought per stretch between tool calls

    Returns:
        None
    """
    run = new_run()
    run.stream_text("Looking for ")
    run.stream_text("MRI papers.")
    step = run.start_tool("search_papers", "MRI")
    run.end_tool(step, True, "8 result(s) on OpenAlex")
    run.stream_text("Next angle.")
    run.finish("stopped")
    snapshot = run.snapshot()
    texts = [item["text"] for item in snapshot["steps"]]  # type: ignore[index, union-attr]
    assert texts == ["Looking for MRI papers.", "8 result(s) on OpenAlex", "Next angle."]
    assert snapshot["state"] == "not_running" and snapshot["phase"] == "stopped"


def test_snapshot_reports_token_use_of_every_pass() -> None:
    """
    Report the input and output tokens summed over the model calls of the run

    Returns:
        None
    """
    run = new_run()
    run.meter.add_usage(AnswerTokens(input=1000, output=50))
    run.meter.add_usage(AnswerTokens(input=1500, output=70))
    assert run.snapshot()["tokens"] == {"input": 2500, "output": 120}


def test_run_stops_itself_when_no_page_reads_it() -> None:
    """
    Stop a run nobody read for too long, with its own note; a read keeps it alive

    Returns:
        None
    """
    run = new_run()
    run.touch()
    now = run.last_read
    assert not run.stop_if_orphaned(now + ORPHAN_SECONDS - 1)
    assert run.stop_if_orphaned(now + ORPHAN_SECONDS + 1)
    assert run.cancel.is_set() and run.stop_reason == STOPPED_ORPHANED
    run.stop()
    assert run.stop_reason == STOPPED_ORPHANED


def test_work_notes_why_the_run_stopped(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    End with the note of the first stop reason (page closed)

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    request = SearchRequest("x", "description", "2024-01-01", "2024-12-31", True)
    monkeypatch.setattr(runner, "run_pass", lambda run, request, available, number: run.stop(STOPPED_ORPHANED))
    run = new_run()
    runner.work(run, request)
    assert run.phase == "stopped" and run.steps[-1].text == STOPPED_ORPHANED


def test_registry_forgets_oldest_finished_runs() -> None:
    """
    Keep a bounded number of finished runs, never a running one

    Returns:
        None
    """
    registry = RunRegistry()
    running = registry.create(frozenset())
    finished: List[SearchRun] = []
    for _ in range(12):
        run = registry.create(frozenset())
        run.finish("stopped")
        finished.append(run)
    assert registry.get(running.id) is running
    assert registry.get(finished[0].id) is None
    assert registry.get(finished[-1].id) is finished[-1]


def test_system_prompt_fills_request() -> None:
    """
    Put the context, period and web switch in the system prompt, with no paper count

    Returns:
        None
    """
    request = SearchRequest("ex vivo MRI", "description", "2024-01-01", "2024-12-31", False)
    prompt = system_prompt(request)
    assert "ex vivo MRI" in prompt and "2024-01-01" in prompt and "until the researcher stops you" in prompt
    assert "Web search is off" in prompt


def test_later_passes_list_earlier_searches_and_proposals() -> None:
    """
    Start each later pass with the searches run and the papers proposed so far

    Returns:
        None
    """
    request = SearchRequest("MRI", "description", "2024-01-01", "2024-12-31", True)
    run = new_run()
    for _ in range(2):
        run.end_tool(run.start_tool("search_arxiv", "ex vivo MRI"), True, "3 result(s)")
    run.end_tool(run.start_tool("read_web_page", "https://x.org"), True, "page read")
    run.propose(Proposal(id=0, title="Paper A", reason="r"))
    assert pass_messages(run, request, 1)[1]["content"] == [{"type": "text", "text": "Start the search."}]
    follow_up = str(pass_messages(run, request, 2)[1]["content"])
    assert follow_up.count("search_arxiv: ex vivo MRI") == 1
    assert "read_web_page" not in follow_up and "- Paper A" in follow_up


def test_search_runs_passes_until_stopped(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Chain passes until the user stops, then end as stopped; end as failed when the agent raises

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    request = SearchRequest("x", "description", "2024-01-01", "2024-12-31", True)
    passes: List[int] = []

    def fake_pass(run: SearchRun, request: SearchRequest, available: Dict[str, object], number: int) -> None:
        passes.append(number)
        if number == 3:
            run.cancel.set()

    monkeypatch.setattr(runner, "run_pass", fake_pass)
    stopped = new_run()
    runner.work(stopped, request)
    assert passes == [1, 2, 3] and stopped.phase == "stopped"
    notes = [step.text for step in stopped.steps]
    assert notes == ["Pass 1 done: looking for new angles…", "Pass 2 done: looking for new angles…", "Stopped by you."]

    def boom(run: SearchRun, request: SearchRequest, available: Dict[str, object], number: int) -> None:
        raise RuntimeError("provider down")

    monkeypatch.setattr(runner, "run_pass", boom)
    failed = new_run()
    runner.work(failed, request)
    assert failed.phase == "failed" and "provider down" in failed.error


def test_live_routes_start_stream_and_stop(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Start a search, read its state and events, stop it; 404 for an unknown run

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    from views import research

    started = threading.Event()

    def fake_pass(run: SearchRun, request: SearchRequest, available: Dict[str, object], number: int) -> None:
        started.set()
        run.cancel.wait(5)

    monkeypatch.setattr(runner, "run_pass", fake_pass)
    app = FastAPI()
    app.include_router(research.router)
    client = TestClient(app)
    body = {"context": "MRI", "kind": "description", "date_from": "2024-01-01", "date_to": "2024-12-31"}
    run_id = client.post("/research/live", json=body).json()["run_id"]
    assert started.wait(5)
    assert client.get(f"/research/live/{run_id}").json()["phase"] == "running"
    assert client.post(f"/research/live/{run_id}/stop").status_code == 200
    events = client.get(f"/research/live/{run_id}/events").text
    assert '"phase": "stopped"' in events
    assert client.get("/research/live/unknown").status_code == 404
    assert client.post("/research/live", json={**body, "date_from": "2024"}).status_code == 422


def test_continue_route_restores_crashed_run(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Continue a crashed run: keep its steps, proposals, passes and tokens, start with the follow-up pass

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    from views import research

    numbers: List[int] = []
    restored: List[Dict[str, object]] = []

    def fake_pass(run: SearchRun, request: SearchRequest, available: Dict[str, object], number: int) -> None:
        numbers.append(number)
        restored.append(run.snapshot())
        run.stop()

    monkeypatch.setattr(runner, "run_pass", fake_pass)
    app = FastAPI()
    app.include_router(research.router)
    client = TestClient(app)
    resume = {
        "steps": [
            {"kind": "thought", "text": "Looking"},
            {"kind": "tool", "tool": "search_arxiv", "status": "running", "detail": "MRI"},
        ],
        "proposals": [{"title": "Paper A", "reason": "r", "pdf_url": "https://x.org/a.pdf", "found_with": "arxiv"}],
        "passes": 3,
        "tokens": {"input": 900, "output": 40},
    }
    body = {
        "context": "MRI",
        "kind": "description",
        "date_from": "2024-01-01",
        "date_to": "2024-12-31",
        "resume": resume,
    }
    assert client.post("/research/live", json=body).status_code == 200
    for _ in range(50):
        if restored:
            break
        threading.Event().wait(0.1)
    state = restored[0]
    assert numbers == [4]
    steps = state["steps"]
    assert [step["status"] for step in steps][:2] == ["ok", "failed"]  # type: ignore[index, union-attr]
    assert steps[-1]["text"] == "Continuing where the search stopped…"  # type: ignore[index]
    assert state["proposals"][0]["pdf_url"] == "https://x.org/a.pdf"  # type: ignore[index]
    assert state["passes"] == 3 and state["tokens"] == {"input": 900, "output": 40}


def test_restored_proposals_are_not_proposed_again() -> None:
    """
    Refuse a paper the crashed run already proposed

    Returns:
        None
    """
    run = new_run()
    run.restore([], [Proposal(id=7, title="Paper A", reason="r")], 1, AnswerTokens())
    run.remember("paper a")
    with pytest.raises(ToolError, match="already proposed"):
        propose(run, title="Paper A")
    assert run.proposals[0].id == 1
