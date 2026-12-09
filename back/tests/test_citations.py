from pathlib import Path
from typing import List

import pymupdf
import pytest
from conftest import SessionFactory

from controllers.citations.normalize import normalize
from controllers.citations.parse import CitationRef, parse_citations
from controllers.citations.pdf_layout import read_pdf, render_page_png, span_rects
from controllers.citations.resolve import CitationStatus, cite_summary, strip_markers
from controllers.citations.sentences import (
    MAX_SENTENCE_CHARS,
    number_sentences,
    split_sentences,
)
from controllers.citations.source import (
    SourceText,
    load_source,
    pdf_source,
    text_source,
)
from controllers.SummarizeManager import SummarizeManager
from db.models import Summary

TEXT = (
    "The project started in March 2024. Revenue grew by 14% in 2025, driven by exports.\n\n"
    "- Alice leads the team\n"
    "- Bob owns the budget\n\n"
    "The board approved the merger on 3 June."
)
PNG_SIGNATURE = b"\x89PNG"
PDF_LINES = ["The first page talks about cats.", "Revenue grew by 14% in 2025 thanks to dogs."]
PAGE_ORIGIN = (72, 72)


def sentence_texts(text: str) -> List[str]:
    """
    Split a text and return the sentence strings

    Args:
        text (str): source text
    Returns:
        List[str]: sentences
    """
    return [text[sentence.start : sentence.end] for sentence in split_sentences(text)]


def make_pdf(path: Path, lines: List[str]) -> Path:
    """
    Write a PDF with one line of text per page

    Args:
        path (Path): output path
        lines (List[str]): text of each page
    Returns:
        Path: written PDF
    """
    document = pymupdf.open()
    for line in lines:
        document.new_page().insert_text(PAGE_ORIGIN, line)
    document.save(path)
    document.close()
    return path


def test_normalize_joins_hyphenated_words_and_maps_back() -> None:
    """
    Check hyphenation, ligatures, quotes and spacing are normalized with a correct offset map
    """
    source = "Exam-\n  ple   of ﬁne “quotes”"
    normalized = normalize(source)
    assert normalized.text == 'example of fine "quotes"'
    start = normalized.text.index("fine")
    begin, end = normalized.source_span(start, start + len("fine"))
    assert source[begin:end] == "ﬁne"


def test_split_sentences_on_terminators_paragraphs_and_list_items() -> None:
    """
    Check sentences end at terminators, blank lines and list items
    """
    assert sentence_texts(TEXT) == [
        "The project started in March 2024.",
        "Revenue grew by 14% in 2025, driven by exports.",
        "- Alice leads the team",
        "- Bob owns the budget",
        "The board approved the merger on 3 June.",
    ]


def test_split_sentences_cuts_long_runs() -> None:
    """
    Check a sentence without punctuation is cut under MAX_SENTENCE_CHARS
    """
    text = " ".join(["word"] * 300)
    assert all(len(sentence) <= MAX_SENTENCE_CHARS for sentence in sentence_texts(text))
    assert " ".join(sentence_texts(text)) == text


def test_split_sentences_assigns_pages() -> None:
    """
    Check each sentence gets the page holding its start
    """
    text = "Page one. Still one.\n\nPage two."
    pages = [sentence.page for sentence in split_sentences(text, [0, text.index("Page two")])]
    assert pages == [0, 0, 1]


def test_number_sentences_prefixes_each_line() -> None:
    """
    Check the LLM input numbers sentences one per line, inner newlines collapsed
    """
    text = "First\nline. Second."
    assert number_sentences(text, split_sentences(text)) == "[S1] First line.\n[S2] Second."


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        ("12", [CitationRef(12, 12, None)]),
        ("S3-S5", [CitationRef(3, 5, None)]),
        ("5-3", [CitationRef(3, 5, None)]),
        ('2: "grew by 14%, in 2025"', [CitationRef(2, 2, "grew by 14%, in 2025")]),
        ("3; 8", [CitationRef(3, 3, None), CitationRef(8, 8, None)]),
        ("1, 2", [CitationRef(1, 1, None), CitationRef(2, 2, None)]),
        ("see above", None),
        ("x", None),
    ],
)
def test_parse_citations(content: str, expected: List[CitationRef]) -> None:
    """
    Check citation brackets parse, and other brackets are rejected

    Args:
        content (str): bracket content
        expected (List[CitationRef]): parsed references, None when not a citation
    """
    assert parse_citations(content) == expected


def test_cite_summary_resolves_exact_quote() -> None:
    """
    Check a quote is located exactly inside its sentence, with context
    """
    summary = 'Revenue rose [2: "grew by 14% in 2025"].'
    cited = cite_summary(summary, text_source(TEXT))
    assert cited.text == "Revenue rose[c1]."
    assert cited.plain == "Revenue rose."
    citation = cited.citations[0]
    assert citation.status == CitationStatus.EXACT
    assert TEXT[citation.start : citation.end] == "grew by 14% in 2025"
    assert citation.before.endswith("Revenue ")
    assert citation.after.startswith(", driven")


def test_cite_summary_whole_sentence_range() -> None:
    """
    Check a sentence range without quote highlights the whole range
    """
    cited = cite_summary("Team [3-4].", text_source(TEXT))
    assert cited.citations[0].text == "- Alice leads the team\n- Bob owns the budget"


def test_cite_summary_fuzzy_quote() -> None:
    """
    Check a slightly altered quote is still located (fuzzy)
    """
    cited = cite_summary('Merger [5: "board approved the mergers on 3 June"].', text_source(TEXT))
    citation = cited.citations[0]
    assert citation.status == CitationStatus.FUZZY
    assert "board approved the merger on 3 June" in citation.text


def test_cite_summary_wrong_sentence_number_finds_exact_quote_elsewhere() -> None:
    """
    Check a verbatim quote cited with a wrong sentence number is still found
    """
    cited = cite_summary('Merger [1: "approved the merger"].', text_source(TEXT))
    citation = cited.citations[0]
    assert citation.status == CitationStatus.EXACT
    assert citation.text == "approved the merger"


def test_cite_summary_invented_quote_falls_back_to_sentence() -> None:
    """
    Check an invented quote highlights its cited sentence, flagged approximate
    """
    cited = cite_summary('Claim [1: "completely unrelated invented words here"].', text_source(TEXT))
    citation = cited.citations[0]
    assert citation.status == CitationStatus.APPROXIMATE
    assert citation.text == "The project started in March 2024."


def test_cite_summary_drops_out_of_range_and_keeps_other_brackets() -> None:
    """
    Check unknown sentence numbers vanish while links and plain brackets stay
    """
    summary = "Fact [99]. See [docs](http://x) and [note]."
    cited = cite_summary(summary, text_source(TEXT))
    assert cited.text == "Fact. See [docs](http://x) and [note]."
    assert cited.citations == []


def test_cite_summary_reuses_number_for_same_span() -> None:
    """
    Check citing the same span twice reuses its number
    """
    cited = cite_summary("A [1]. B [2]. C [1].", text_source(TEXT))
    assert cited.text == "A[c1]. B[c2]. C[c1]."
    assert len(cited.citations) == 2


def test_strip_markers() -> None:
    """
    Check markers and their leading spaces are removed
    """
    assert strip_markers("A [c1][c2]. B[c3].") == "A. B."


def test_pdf_layout_locates_quote_on_its_page(tmp_path: Path) -> None:
    """
    Check a PDF quote resolves to rectangles on the right page

    Args:
        tmp_path (Path): pytest temporary folder
    """
    pdf = make_pdf(tmp_path / "doc.pdf", PDF_LINES)
    source = pdf_source(str(pdf))
    assert source is not None and source.layout is not None
    sentence = next(s for s in source.sentences if "Revenue" in source.text[s.start : s.end])
    cited = cite_summary(f'Growth [{sentence.number}: "grew by 14%"].', source)
    citation = cited.citations[0]
    assert citation.page == 1
    assert len(citation.rects) == 1
    rect = citation.rects[0]
    assert rect.page == 1
    assert 0 < rect.x0 < rect.x1 < 1
    assert 0 < rect.y0 < rect.y1 < 1


def test_span_rects_one_per_line(tmp_path: Path) -> None:
    """
    Check a span over two lines gives two rectangles

    Args:
        tmp_path (Path): pytest temporary folder
    """
    document = pymupdf.open()
    document.new_page().insert_text(PAGE_ORIGIN, "First line here\nSecond line here")
    path = tmp_path / "lines.pdf"
    document.save(path)
    document.close()
    pdf_text = read_pdf(str(path))
    start = pdf_text.text.index("line here")
    end = pdf_text.text.index("Second") + len("Second")
    assert len(span_rects(pdf_text, start, end)) == 2


def test_render_page_png(tmp_path: Path) -> None:
    """
    Check a page renders as PNG and a missing page raises IndexError

    Args:
        tmp_path (Path): pytest temporary folder
    """
    pdf = str(make_pdf(tmp_path / "doc.pdf", PDF_LINES))
    assert render_page_png(pdf, 1).startswith(PNG_SIGNATURE)
    with pytest.raises(IndexError):
        render_page_png(pdf, len(PDF_LINES))


def test_load_source_reads_text_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Check a text file source has sentences and no page layout

    Args:
        tmp_path (Path): pytest temporary folder
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    """
    path = tmp_path / "notes.md"
    path.write_text(TEXT, encoding="utf-8")
    monkeypatch.setattr("controllers.citations.source.read_text", lambda file: Path(file).read_text())
    source = load_source(str(path))
    assert source.layout is None
    assert len(source.sentences) == len(sentence_texts(TEXT))


def test_summary_job_stores_citations(
    session_factory: SessionFactory, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Check the summary job stores the plain summary, the marked summary and its citations

    Args:
        session_factory (SessionFactory): fixture
        tmp_path (Path): pytest temporary folder
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    """
    path = tmp_path / "notes.md"
    path.write_text(TEXT, encoding="utf-8")
    prompts: List[str] = []

    def fake_llm(setting_prefix: str, prompt: str, input_text: str) -> tuple[str, str, str]:
        prompts.append(input_text)
        answer = "growth" if "keywords" in prompt.lower() else 'Revenue rose [2: "grew by 14%"].'
        return "test", "model", answer

    monkeypatch.setattr("controllers.SummarizeManager.read_content", lambda file: TEXT)
    monkeypatch.setattr("controllers.SummarizeManager.load_source", lambda file: text_source(TEXT))
    monkeypatch.setattr("controllers.SummarizeManager.get_prompt", lambda key: key)
    monkeypatch.setattr("controllers.SummarizeManager.request_llm", fake_llm)

    with session_factory() as db:
        SummarizeManager.process(str(path), db)
        db.commit()
        row = db.get(Summary, str(path))
    assert row is not None
    assert row.summary == "Revenue rose."
    assert row.cited_summary == "Revenue rose[c1]."
    assert "[S2] Revenue grew by 14% in 2025" in prompts[1]
    record = SummarizeManager.get(str(path))
    assert record is not None
    assert record["citations"][0]["text"] == "grew by 14%"
    assert record["citations_stale"] is False
    path.write_text(TEXT + " Edited.", encoding="utf-8")
    stale = SummarizeManager.get(str(path))
    assert stale is not None and stale["citations_stale"] is True


def test_source_text_without_sentences_is_not_paged() -> None:
    """
    Check an empty text gives no sentence and no layout
    """
    source: SourceText = text_source("   ")
    assert source.sentences == [] and not source.is_paged
