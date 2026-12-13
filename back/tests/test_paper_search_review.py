from typing import Dict, List, Optional

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from controllers.PaperQueryWriter import MAX_QUERIES, QueryError
from controllers.PaperSearchReview import (
    MAX_ROUNDS,
    MAX_TITLE_CHARS,
    QueryRun,
    build_refine_prompt,
    build_report_prompt,
    parse_refinement,
    parse_report,
    refine_queries,
    write_report,
)

CONTEXT = "ex vivo MRI of the human brain"


def make_run(
    number: int,
    query: str,
    total: Optional[int] = 10,
    round_number: int = 1,
    discarded: bool = False,
) -> QueryRun:
    """
    Build a query run with two sample titles

    Args:
        number (int): query number
        query (str): query
        total (Optional[int]): OpenAlex hits, None when rejected
        round_number (int): round of the query
        discarded (bool): already discarded
    Returns:
        QueryRun: run
    """
    return QueryRun(
        number=number,
        round=round_number,
        query=query,
        total=total,
        titles=["Brain MRI atlas", "Postmortem imaging"],
        discarded=discarded,
    )


class RecordingLlm:
    """Fake LLM answering a fixed text and recording prompts."""

    def __init__(self, answer: str) -> None:
        """
        Store the answer to give

        Args:
            answer (str): answer
        Returns:
            None
        """
        self.answer = answer
        self.prompts: List[str] = []

    def __call__(self, prompt: str) -> str:
        """
        Record the prompt and answer

        Args:
            prompt (str): prompt
        Returns:
            str: fixed answer
        """
        self.prompts.append(prompt)
        return self.answer


def test_refine_prompt_shows_hits_titles_rejections_and_round() -> None:
    """
    Describe every run (hits, titles, rejection, discard) and the round count

    Returns:
        None
    """
    runs = [
        make_run(1, "MRI AND histology"),
        make_run(2, "bad (query", total=None),
        make_run(3, "brain", total=90_000, round_number=2, discarded=True),
    ]
    prompt = build_refine_prompt(CONTEXT, "description", runs)
    assert "Query 1 (round 1): MRI AND histology" in prompt
    assert "OpenAlex hits: 10" in prompt
    assert "- Brain MRI atlas" in prompt
    assert "OpenAlex rejected this query" in prompt
    assert "Query 3 (round 2) [discarded]: brain" in prompt
    assert f"Round 2 of {MAX_ROUNDS} is done" in prompt
    assert "Query syntax" in prompt
    assert CONTEXT in prompt


def test_parse_refinement_drops_repeats_and_unknown_discards() -> None:
    """
    Keep only new queries and discards naming a kept query

    Returns:
        None
    """
    runs = [make_run(1, "MRI AND histology"), make_run(2, "old", discarded=True)]
    answer = (
        'Here: {"done": false, "discard": [1, "2", 7, "x"], '
        '"queries": ["mri   and HISTOLOGY", "postmortem AND MRI", ""]}'
    )
    refinement = parse_refinement(answer, runs)
    assert refinement.discard == [1]
    assert refinement.queries == ["postmortem AND MRI"]
    assert refinement.done is False


def test_parse_refinement_is_done_without_new_query() -> None:
    """
    End the search when the AI says done, or proposes only repeats

    Returns:
        None
    """
    runs = [make_run(1, "MRI")]
    stop = parse_refinement('{"done": true, "queries": ["new"]}', runs)
    assert stop.done is True
    assert stop.queries == []
    repeats = parse_refinement('{"done": false, "queries": ["MRI"]}', runs)
    assert repeats.done is True


def test_parse_refinement_caps_new_queries() -> None:
    """
    Keep at most MAX_QUERIES new queries

    Returns:
        None
    """
    queries = ", ".join(f'"q{index}"' for index in range(MAX_QUERIES + 4))
    refinement = parse_refinement(f'{{"done": false, "queries": [{queries}]}}', [make_run(1, "x")])
    assert len(refinement.queries) == MAX_QUERIES


@pytest.mark.parametrize("answer", ["no object", "{broken", '["a list"]'])
def test_parse_refinement_rejects_unusable_answers(answer: str) -> None:
    """
    Fail with QueryError when the answer holds no JSON object

    Args:
        answer (str): LLM answer
    Returns:
        None
    """
    with pytest.raises(QueryError):
        parse_refinement(answer, [make_run(1, "x")])


def test_refine_stops_at_round_limit_without_llm() -> None:
    """
    Answer done at the round limit, never calling the LLM

    Returns:
        None
    """
    llm = RecordingLlm('{"done": false, "queries": ["more"]}')
    runs = [make_run(1, "x", round_number=MAX_ROUNDS)]
    assert refine_queries(CONTEXT, "description", runs, llm).done is True
    assert llm.prompts == []


def test_refine_calls_llm_before_round_limit() -> None:
    """
    Ask the LLM for the next round while rounds remain

    Returns:
        None
    """
    llm = RecordingLlm('{"done": false, "discard": [], "queries": ["more"]}')
    refinement = refine_queries(CONTEXT, "papers", [make_run(1, "x")], llm)
    assert refinement.queries == ["more"]
    assert "library holds these papers" in llm.prompts[0]


def test_refine_requires_context_and_runs() -> None:
    """
    Refuse a refinement without context or without any run

    Returns:
        None
    """
    llm = RecordingLlm("{}")
    with pytest.raises(QueryError):
        refine_queries("  ", "description", [make_run(1, "x")], llm)
    with pytest.raises(QueryError):
        refine_queries(CONTEXT, "description", [], llm)


def test_query_run_clips_titles() -> None:
    """
    Collapse whitespace and cap the length of sample titles

    Returns:
        None
    """
    run = QueryRun(number=1, round=1, query="x", titles=["a \n b", "t" * (MAX_TITLE_CHARS + 9)])
    assert run.titles[0] == "a b"
    assert len(run.titles[1]) == MAX_TITLE_CHARS


def test_report_prompt_lists_rounds_found_and_papers() -> None:
    """
    Give the report prompt the runs, round count, kept count and top papers

    Returns:
        None
    """
    runs = [make_run(1, "a"), make_run(2, "b", round_number=2)]
    prompt = build_report_prompt(CONTEXT, "description", runs, 42, ["Top paper"])
    assert "2 round(s)" in prompt
    assert "kept 42 paper(s)" in prompt
    assert "- Top paper" in prompt
    assert "## Next steps" in prompt
    assert "(none)" in build_report_prompt(CONTEXT, "description", runs, 0, [])


@pytest.mark.parametrize(
    "answer",
    ["## Search\nok", "```markdown\n## Search\nok\n```", "```\n## Search\nok```", "  ## Search\nok \n"],
)
def test_parse_report_strips_whole_answer_fence(answer: str) -> None:
    """
    Remove a code fence wrapping the whole Markdown answer

    Args:
        answer (str): LLM answer
    Returns:
        None
    """
    assert parse_report(answer) == "## Search\nok"


def test_write_report_rejects_empty_answer() -> None:
    """
    Fail with QueryError when the AI writes nothing

    Returns:
        None
    """
    with pytest.raises(QueryError):
        write_report(CONTEXT, "description", [make_run(1, "x")], 0, [], RecordingLlm("  "))


def review_client(monkeypatch: pytest.MonkeyPatch, answer: str) -> TestClient:
    """
    Build a client of the research routes with a fixed LLM answer

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
        answer (str): LLM answer
    Returns:
        TestClient: client
    """
    from views import research

    monkeypatch.setattr(research, "ask_research_llm", RecordingLlm(answer))
    app = FastAPI()
    app.include_router(research.router)
    return TestClient(app)


RUN_BODY: Dict[str, object] = {
    "context": CONTEXT,
    "kind": "description",
    "runs": [{"number": 1, "round": 1, "query": "MRI", "total": 5, "titles": ["A"]}],
}


def test_ai_refine_route_returns_decision(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Answer the parsed refinement of the LLM

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    client = review_client(monkeypatch, '{"done": false, "discard": [1], "queries": ["b"]}')
    response = client.post("/research/ai-refine", json=RUN_BODY)
    assert response.status_code == 200
    assert response.json() == {"done": False, "discard": [1], "queries": ["b"]}


def test_ai_refine_route_validates_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Refuse a body without runs, or with a run past the round limit

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    client = review_client(monkeypatch, "{}")
    assert client.post("/research/ai-refine", json={**RUN_BODY, "runs": []}).status_code == 422
    late = [{"number": 1, "round": MAX_ROUNDS + 1, "query": "x"}]
    assert client.post("/research/ai-refine", json={**RUN_BODY, "runs": late}).status_code == 422


def test_ai_report_route_returns_markdown(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Answer the Markdown feedback of the LLM

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    client = review_client(monkeypatch, "## Search\nDone.")
    body = {**RUN_BODY, "found": 3, "papers": ["A"]}
    response = client.post("/research/ai-report", json=body)
    assert response.status_code == 200
    assert response.json() == {"report": "## Search\nDone."}
