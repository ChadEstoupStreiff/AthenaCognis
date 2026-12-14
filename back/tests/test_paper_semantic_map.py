import json
from datetime import datetime
from typing import Dict, List, Optional

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from controllers import PaperSemanticMap
from controllers.PaperQueryWriter import QueryError
from controllers.PaperSemanticMap import (
    MAX_SUMMARY_CHARS,
    MAX_THEMES,
    MAX_THEMES_PER_PAPER,
    MIN_THEMES,
    MapPaper,
    SemanticMap,
    build_map_prompt,
    decode_map,
    generate_map,
    parse_map,
    serialize_map,
    theme_range,
)
from controllers.SummarizeManager import SummaryRecord

PAPERS = [
    MapPaper(path="/shared/a.pdf", title="Brain MRI atlas", year="2024"),
    MapPaper(path="/shared/b.pdf", title="Tractography review", year=""),
    MapPaper(path="/shared/c.pdf", title="", year="2020"),
]


def make_summary(path: str, summary: str) -> SummaryRecord:
    """
    Build a stored summary record

    Args:
        path (str): file
        summary (str): summary text
    Returns:
        SummaryRecord: record
    """
    return SummaryRecord(
        file=path,
        date=datetime(2026, 1, 1),
        summary=summary,
        keywords=["MRI", "brain"],
        cited_summary=None,
        citations=[],
        citations_stale=False,
    )


def no_summary(path: str) -> Optional[SummaryRecord]:
    """
    Answer no summary for any file

    Args:
        path (str): file
    Returns:
        Optional[SummaryRecord]: always None
    """
    return None


def map_answer(themes: List[Dict[str, object]], papers: List[Dict[str, object]]) -> str:
    """
    Write an LLM answer holding a map

    Args:
        themes (List[Dict[str, object]]): themes
        papers (List[Dict[str, object]]): assignments
    Returns:
        str: answer with chatter around the JSON
    """
    return f"Here is the map:\n```json\n{json.dumps({'themes': themes, 'papers': papers})}\n```"


def test_prompt_numbers_papers_with_summaries_and_fallbacks() -> None:
    """
    Number papers, add keywords and a capped summary, fall back to file name and "(no summary)"

    Returns:
        None
    """
    long_summary = "word " * MAX_SUMMARY_CHARS
    summaries = {"/shared/a.pdf": make_summary("/shared/a.pdf", long_summary)}
    prompt = build_map_prompt(PAPERS, summaries.get)
    assert "[1] Brain MRI atlas (2024)" in prompt
    assert "Keywords: MRI, brain" in prompt
    assert long_summary.strip() not in prompt
    assert "[2] Tractography review\n" in prompt
    assert "[3] c.pdf (2020)" in prompt
    assert "(no summary)" in prompt
    assert "These 3 papers" in prompt


def test_theme_range_grows_with_library_and_is_capped() -> None:
    """
    Ask more themes for larger libraries, within bounds

    Returns:
        None
    """
    assert theme_range(2) == (MIN_THEMES, MIN_THEMES + 1)
    assert theme_range(20)[1] > theme_range(4)[1]
    assert theme_range(500)[1] == MAX_THEMES


def test_parse_map_cleans_themes_and_assignments() -> None:
    """
    Keep known themes, one nesting level, valid paper numbers, capped themes per paper

    Returns:
        None
    """
    themes: List[Dict[str, object]] = [
        {"id": "T1", "label": "  Ex vivo   MRI ", "parent": None, "description": "Fixed tissue."},
        {"id": "T2", "label": "Tractography", "parent": "T1"},
        {"id": "T3", "label": "Deep nesting", "parent": "T2"},
        {"id": "T1", "label": "Duplicate id"},
        {"id": "T4", "label": "Self parent", "parent": "T4"},
        {"id": "T5", "label": "Unused"},
        {"id": "", "label": "No id"},
    ]
    papers: List[Dict[str, object]] = [
        {"paper": 1, "themes": ["T2", "T2", "T9"]},
        {"paper": "[2]", "themes": ["T3", "T4", "T1", "T2"]},
        {"paper": 1, "themes": ["T4"]},
        {"paper": 9, "themes": ["T1"]},
        {"paper": 3, "themes": ["T9"]},
    ]
    found_themes, assignments = parse_map(map_answer(themes, papers), PAPERS)
    by_id = {theme.id: theme for theme in found_themes}
    assert by_id["T1"].label == "Ex vivo MRI"
    assert by_id["T2"].parent == "T1"
    assert by_id["T3"].parent is None
    assert by_id["T4"].parent is None
    assert "T5" not in by_id
    assert [(item.path, item.themes) for item in assignments] == [
        ("/shared/a.pdf", ["T2"]),
        ("/shared/b.pdf", ["T3", "T4", "T1"][:MAX_THEMES_PER_PAPER]),
    ]


def test_parse_map_keeps_parent_of_used_sub_theme() -> None:
    """
    Keep a parent theme holding no paper directly when a sub-theme is used

    Returns:
        None
    """
    themes: List[Dict[str, object]] = [
        {"id": "T1", "label": "Broad"},
        {"id": "T2", "label": "Narrow", "parent": "T1"},
    ]
    found_themes, _ = parse_map(map_answer(themes, [{"paper": 1, "themes": ["T2"]}]), PAPERS)
    assert [theme.id for theme in found_themes] == ["T1", "T2"]


@pytest.mark.parametrize(
    "answer",
    [
        "no json",
        map_answer([{"id": "T1", "label": "x"}], []),
        map_answer([], [{"paper": 1, "themes": ["T1"]}]),
    ],
)
def test_parse_map_rejects_maps_without_assignment(answer: str) -> None:
    """
    Fail with QueryError when no paper lands in a known theme

    Args:
        answer (str): LLM answer
    Returns:
        None
    """
    with pytest.raises(QueryError):
        parse_map(answer, PAPERS)


def test_generate_map_records_papers_sent() -> None:
    """
    Date the map and record every paper sent, mapped or not

    Returns:
        None
    """
    answer = map_answer([{"id": "T1", "label": "MRI"}], [{"paper": 1, "themes": ["T1"]}])
    result = generate_map(PAPERS, lambda prompt: answer, no_summary)
    assert result.paths == [paper.path for paper in PAPERS]
    assert [item.path for item in result.papers] == ["/shared/a.pdf"]
    assert result.generated_at.startswith("20")


@pytest.mark.parametrize(
    "papers",
    [PAPERS[:1], [PAPERS[0], PAPERS[0]]],
)
def test_generate_map_rejects_bad_paper_lists(papers: List[MapPaper]) -> None:
    """
    Refuse a single paper or a repeated one, never calling the LLM

    Args:
        papers (List[MapPaper]): papers
    Returns:
        None
    """
    calls: List[str] = []

    def llm(prompt: str) -> str:
        """
        Record unexpected calls

        Args:
            prompt (str): prompt
        Returns:
            str: empty answer
        """
        calls.append(prompt)
        return ""

    with pytest.raises(QueryError):
        generate_map(papers, llm, no_summary)
    assert calls == []


def test_map_round_trips_and_bad_storage_reads_as_none() -> None:
    """
    Encode and decode a map; unreadable storage gives None

    Returns:
        None
    """
    answer = map_answer([{"id": "T1", "label": "MRI"}], [{"paper": 2, "themes": ["T1"]}])
    original = generate_map(PAPERS, lambda prompt: answer, no_summary)
    assert decode_map(serialize_map(original)) == original
    assert decode_map(None) is None
    assert decode_map("{not json") is None
    assert decode_map('{"themes": 3}') is None


def test_serialize_map_refuses_oversized_maps(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Fail with QueryError when the map exceeds the storage limit

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    monkeypatch.setattr(PaperSemanticMap, "MAX_STORED_BYTES", 10)
    semantic_map = SemanticMap(generated_at="2026-01-01", paths=[], themes=[], papers=[])
    with pytest.raises(QueryError):
        serialize_map(semantic_map)


def map_client(monkeypatch: pytest.MonkeyPatch, answer: str) -> tuple[TestClient, List[SemanticMap]]:
    """
    Build a client of the research routes with a fixed LLM answer and in-memory storage

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
        answer (str): LLM answer
    Returns:
        tuple[TestClient, List[SemanticMap]]: client, saved maps
    """
    from views import research

    saved: List[SemanticMap] = []
    monkeypatch.setattr(research, "ask_map_llm", lambda prompt: answer)
    monkeypatch.setattr(research.SummarizeManager, "get", no_summary)
    monkeypatch.setattr(research, "save_map", saved.append)
    monkeypatch.setattr(research, "load_map", lambda: saved[-1] if saved else None)
    app = FastAPI()
    app.include_router(research.router)
    return TestClient(app), saved


def test_semantic_map_routes_generate_store_and_read(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Generate, store, then read back the map; read null before any generation

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    answer = map_answer([{"id": "T1", "label": "MRI"}], [{"paper": 1, "themes": ["T1"]}])
    client, saved = map_client(monkeypatch, answer)
    assert client.get("/research/semantic-map").json() is None
    body = {"papers": [paper.dict() for paper in PAPERS]}
    response = client.post("/research/semantic-map", json=body)
    assert response.status_code == 200
    assert response.json()["themes"][0]["label"] == "MRI"
    assert len(saved) == 1
    assert client.get("/research/semantic-map").json()["paths"] == body_paths(body)


def body_paths(body: Dict[str, List[Dict[str, str]]]) -> List[str]:
    """
    Paths of a request body

    Args:
        body (Dict[str, List[Dict[str, str]]]): request body
    Returns:
        List[str]: paths
    """
    return [paper["path"] for paper in body["papers"]]


def test_semantic_map_route_rejects_unusable_answers(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Answer 422 for an unusable map or a too short paper list, storing nothing

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    client, saved = map_client(monkeypatch, "no map")
    body = {"papers": [paper.dict() for paper in PAPERS]}
    assert client.post("/research/semantic-map", json=body).status_code == 422
    short = {"papers": [PAPERS[0].dict()]}
    assert client.post("/research/semantic-map", json=short).status_code == 422
    assert saved == []
