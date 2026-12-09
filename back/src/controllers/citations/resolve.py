"""Resolve parsed citations to exact source spans and rewrite the summary with markers."""

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from enum import Enum
from typing import Dict, List, Match, Optional, Tuple

from controllers.citations.normalize import normalize
from controllers.citations.parse import CITATION_BRACKET, CitationRef, parse_citations
from controllers.citations.pdf_layout import Rect, span_rects
from controllers.citations.source import SourceText

CONTEXT_CHARS = 240
FUZZY_MIN_RATIO = 0.85
FUZZY_WINDOW_SLACK = 2
MARKER = "[c{number}]"
MARKER_PATTERN = re.compile(r"[ \t]*\[c\d+\]")
WORD = re.compile(r"\S+")
WHITESPACE_RUN = re.compile(r"\s+")
LINE_RUN = re.compile(r"[ \t]*\n[ \t]*")
PARAGRAPH_RUN = re.compile(r"\n{2,}")

Span = Tuple[int, int]


class CitationStatus(str, Enum):
    """How precisely a citation was located."""

    EXACT = "exact"
    FUZZY = "fuzzy"
    APPROXIMATE = "approximate"


@dataclass(frozen=True)
class Citation:
    """Located citation: highlighted text with context, pages and rectangles for PDFs."""

    number: int
    first_sentence: int
    last_sentence: int
    start: int
    end: int
    status: CitationStatus
    text: str
    before: str
    after: str
    page: Optional[int] = None
    rects: List[Rect] = field(default_factory=list)


@dataclass(frozen=True)
class CitedSummary:
    """Summary with [cN] markers, the same summary without markers, and its citations."""

    text: str
    plain: str
    citations: List[Citation]


def strip_markers(text: str) -> str:
    """
    Remove the [cN] citation markers of a summary

    Args:
        text (str): summary with markers
    Returns:
        str: summary without markers
    """
    return MARKER_PATTERN.sub("", text)


def sentence_span(source: SourceText, first: int, last: int) -> Span:
    """
    Get the source span covering a sentence range

    Args:
        source (SourceText): source
        first (int): first sentence, 1-based
        last (int): last sentence, 1-based inclusive
    Returns:
        Span: source start and end
    """
    return source.sentences[first - 1].start, source.sentences[last - 1].end


def find_exact(text: str, region: Span, quote: str) -> Optional[Span]:
    """
    Find a quote in a source region, ignoring case, spacing, ligatures and hyphenation

    Args:
        text (str): source text
        region (Span): region searched
        quote (str): quote
    Returns:
        Optional[Span]: source span, None when absent
    """
    haystack = normalize(text[region[0] : region[1]])
    needle = normalize(quote).text
    position = haystack.text.find(needle) if needle else -1
    if position == -1:
        return None
    start, end = haystack.source_span(position, position + len(needle))
    return region[0] + start, region[0] + end


def find_fuzzy(text: str, region: Span, quote: str) -> Optional[Span]:
    """
    Find the word window of a region closest to a quote (similarity >= FUZZY_MIN_RATIO)

    Args:
        text (str): source text
        region (Span): region searched
        quote (str): quote
    Returns:
        Optional[Span]: source span, None when nothing is similar enough
    """
    haystack = normalize(text[region[0] : region[1]])
    needle = normalize(quote).text
    words = list(WORD.finditer(haystack.text))
    needle_words = len(needle.split())
    if not words or not needle_words:
        return None
    best_ratio, best_span = FUZZY_MIN_RATIO, None
    matcher = SequenceMatcher(autojunk=False)
    matcher.set_seq2(needle)
    for size in range(max(1, needle_words - FUZZY_WINDOW_SLACK), needle_words + FUZZY_WINDOW_SLACK + 1):
        for first in range(len(words) - size + 1):
            start, end = words[first].start(), words[first + size - 1].end()
            matcher.set_seq1(haystack.text[start:end])
            if matcher.real_quick_ratio() < best_ratio or matcher.quick_ratio() < best_ratio:
                continue
            ratio = matcher.ratio()
            if ratio >= best_ratio:
                best_ratio, best_span = ratio, (start, end)
    if best_span is None:
        return None
    start, end = haystack.source_span(*best_span)
    return region[0] + start, region[0] + end


def locate_quote(source: SourceText, reference: CitationRef, quote: str) -> Tuple[Span, CitationStatus]:
    """
    Locate a quote near its cited sentences, then anywhere, falling back to the sentences

    Args:
        source (SourceText): source
        reference (CitationRef): cited sentences
        quote (str): verbatim quote
    Returns:
        Tuple[Span, CitationStatus]: source span and precision
    """
    count = len(source.sentences)
    cited = sentence_span(source, reference.first, reference.last)
    nearby = sentence_span(source, max(reference.first - 1, 1), min(reference.last + 1, count))
    found = find_exact(source.text, nearby, quote) or find_exact(source.text, (0, len(source.text)), quote)
    if found is not None:
        return found, CitationStatus.EXACT
    found = find_fuzzy(source.text, nearby, quote)
    if found is not None:
        return found, CitationStatus.FUZZY
    return cited, CitationStatus.APPROXIMATE


def locate(source: SourceText, reference: CitationRef) -> Optional[Tuple[Span, CitationStatus]]:
    """
    Locate a citation in the source

    Args:
        source (SourceText): source
        reference (CitationRef): parsed citation
    Returns:
        Optional[Tuple[Span, CitationStatus]]: span and precision, None when sentences are out of range
    """
    if reference.first < 1 or reference.last > len(source.sentences):
        return None
    if reference.quote:
        return locate_quote(source, reference, reference.quote)
    return sentence_span(source, reference.first, reference.last), CitationStatus.EXACT


def tidy(text: str, paged: bool) -> str:
    """
    Collapse whitespace for display (PDF line breaks inside paragraphs become spaces)

    Args:
        text (str): source excerpt
        paged (bool): text extracted from a PDF
    Returns:
        str: excerpt for display
    """
    if paged:
        paragraphs = PARAGRAPH_RUN.split(LINE_RUN.sub("\n", text))
        return "\n\n".join(WHITESPACE_RUN.sub(" ", paragraph) for paragraph in paragraphs)
    return PARAGRAPH_RUN.sub("\n\n", LINE_RUN.sub("\n", text))


def context_before(text: str, start: int) -> str:
    """
    Get up to CONTEXT_CHARS before a span, starting on a word boundary

    Args:
        text (str): source text
        start (int): span start
    Returns:
        str: preceding text
    """
    begin = max(start - CONTEXT_CHARS, 0)
    if begin > 0:
        space = text.find(" ", begin, start)
        begin = space + 1 if space != -1 else begin
    return text[begin:start]


def context_after(text: str, end: int) -> str:
    """
    Get up to CONTEXT_CHARS after a span, ending on a word boundary

    Args:
        text (str): source text
        end (int): span end
    Returns:
        str: following text
    """
    finish = min(end + CONTEXT_CHARS, len(text))
    if finish < len(text):
        space = text.rfind(" ", end, finish)
        finish = space if space != -1 else finish
    return text[end:finish]


def build_citation(source: SourceText, reference: CitationRef, number: int) -> Optional[Citation]:
    """
    Locate a citation and gather its display data

    Args:
        source (SourceText): source
        reference (CitationRef): parsed citation
        number (int): citation number in the summary
    Returns:
        Optional[Citation]: citation, None when out of range
    """
    located = locate(source, reference)
    if located is None:
        return None
    (start, end), status = located
    paged = source.layout is not None
    rects = span_rects(source.layout, start, end) if source.layout is not None else []
    return Citation(
        number=number,
        first_sentence=reference.first,
        last_sentence=reference.last,
        start=start,
        end=end,
        status=status,
        text=tidy(source.text[start:end], paged),
        before=tidy(context_before(source.text, start), paged),
        after=tidy(context_after(source.text, end), paged),
        page=rects[0].page if rects else source.sentences[reference.first - 1].page,
        rects=rects,
    )


class CitationCollector:
    """Replace citation brackets with [cN] markers while collecting unique citations."""

    def __init__(self, source: SourceText) -> None:
        """
        Start with no citation

        Args:
            source (SourceText): source the citations point to
        Returns:
            None
        """
        self.source = source
        self.citations: List[Citation] = []
        self.numbers: Dict[Span, int] = {}

    def marker(self, reference: CitationRef) -> str:
        """
        Get the marker of a citation, reusing the number of an identical span

        Args:
            reference (CitationRef): parsed citation
        Returns:
            str: "[cN]", empty when the citation is out of range
        """
        citation = build_citation(self.source, reference, len(self.citations) + 1)
        if citation is None:
            return ""
        span = (citation.start, citation.end)
        if span not in self.numbers:
            self.numbers[span] = citation.number
            self.citations.append(citation)
        return MARKER.format(number=self.numbers[span])

    def replace(self, match: Match[str]) -> str:
        """
        Replace one bracket when it holds citations

        Args:
            match (Match[str]): CITATION_BRACKET match
        Returns:
            str: markers, or the bracket untouched when it is not a citation
        """
        references = parse_citations(match.group(1))
        if references is None:
            return match.group(0)
        return "".join(self.marker(reference) for reference in references)


def cite_summary(summary: str, source: SourceText) -> CitedSummary:
    """
    Resolve the citations of an LLM summary against its source

    Args:
        summary (str): LLM summary citing sentence numbers
        source (SourceText): numbered source
    Returns:
        CitedSummary: summary with markers, plain summary, citations
    """
    collector = CitationCollector(source)
    text = CITATION_BRACKET.sub(collector.replace, summary)
    return CitedSummary(text, strip_markers(text), collector.citations)
