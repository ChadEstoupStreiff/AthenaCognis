"""Split a text into numbered sentences that keep their source offsets."""

import bisect
import re
from dataclasses import dataclass
from typing import Iterator, List, Optional, Sequence, Set

MAX_SENTENCE_CHARS = 400
SENTENCE_END = re.compile(r"[.!?…]+[\"'”»)\]]*(?=\s)")
PARAGRAPH_BREAK = re.compile(r"\n[ \t]*\n")
STRUCTURED_LINE = re.compile(r"\n(?=[ \t]*(?:[-*•+]|\d+[.)]|#{1,6}|\|)[ \t])")
WHITESPACE_RUN = re.compile(r"\s+")
WORD_CHAR = re.compile(r"\w")


@dataclass(frozen=True)
class Sentence:
    """One sentence: 1-based number, source span, 0-based page (PDF only)."""

    number: int
    start: int
    end: int
    page: Optional[int]


def cut_positions(text: str) -> List[int]:
    """
    List the offsets where a sentence ends (terminators, paragraph breaks, list lines)

    Args:
        text (str): source text
    Returns:
        List[int]: sorted cut offsets, text end included
    """
    cuts: Set[int] = {len(text)}
    cuts.update(match.end() for match in SENTENCE_END.finditer(text))
    cuts.update(match.start() for match in PARAGRAPH_BREAK.finditer(text))
    cuts.update(match.start() for match in STRUCTURED_LINE.finditer(text))
    return sorted(cuts)


def trimmed(text: str, start: int, end: int) -> tuple[int, int]:
    """
    Shrink a span to exclude its leading and trailing whitespace

    Args:
        text (str): source text
        start (int): span start
        end (int): span end (exclusive)
    Returns:
        tuple[int, int]: trimmed span (start == end when blank)
    """
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return start, end


def split_long(text: str, start: int, end: int) -> Iterator[tuple[int, int]]:
    """
    Cut a span longer than MAX_SENTENCE_CHARS at whitespace

    Args:
        text (str): source text
        start (int): span start
        end (int): span end (exclusive)
    Returns:
        Iterator[tuple[int, int]]: trimmed pieces in order
    """
    while end - start > MAX_SENTENCE_CHARS:
        limit = start + MAX_SENTENCE_CHARS
        cut = text.rfind(" ", start + MAX_SENTENCE_CHARS // 2, limit)
        cut = limit if cut == -1 else cut
        yield trimmed(text, start, cut)
        start, end = trimmed(text, cut, end)
    yield start, end


def page_of(offset: int, page_starts: Sequence[int]) -> Optional[int]:
    """
    Find the page holding a text offset

    Args:
        offset (int): text offset
        page_starts (Sequence[int]): offset of each page start (empty when not paged)
    Returns:
        Optional[int]: 0-based page, None when not paged
    """
    if not page_starts:
        return None
    return max(bisect.bisect_right(page_starts, offset) - 1, 0)


def split_sentences(text: str, page_starts: Sequence[int] = ()) -> List[Sentence]:
    """
    Split a text into sentences with source offsets

    Args:
        text (str): source text
        page_starts (Sequence[int]): offset of each page start (empty when not paged)
    Returns:
        List[Sentence]: sentences holding at least one word character, numbered from 1
    """
    sentences: List[Sentence] = []
    previous = 0
    for cut in cut_positions(text):
        start, end = trimmed(text, previous, cut)
        previous = cut
        for piece_start, piece_end in split_long(text, start, end):
            if WORD_CHAR.search(text, piece_start, piece_end) is None:
                continue
            page = page_of(piece_start, page_starts)
            sentences.append(Sentence(len(sentences) + 1, piece_start, piece_end, page))
    return sentences


def number_sentences(text: str, sentences: Sequence[Sentence]) -> str:
    """
    Render sentences one per line, prefixed with their number, for the LLM

    Args:
        text (str): source text
        sentences (Sequence[Sentence]): sentences of the text
    Returns:
        str: "[S1] first sentence" lines
    """
    return "\n".join(
        f"[S{sentence.number}] {WHITESPACE_RUN.sub(' ', text[sentence.start : sentence.end])}"
        for sentence in sentences
    )
