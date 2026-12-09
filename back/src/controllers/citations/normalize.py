"""Text normalization that keeps a map back to the source offsets."""

from dataclasses import dataclass
from typing import Dict, List, Tuple

LIGATURES: Dict[str, str] = {
    "ﬀ": "ff",
    "ﬁ": "fi",
    "ﬂ": "fl",
    "ﬃ": "ffi",
    "ﬄ": "ffl",
    "ﬅ": "st",
    "ﬆ": "st",
}
EQUIVALENT_CHARS: Dict[str, str] = {
    "‘": "'",
    "’": "'",
    "‚": "'",
    "`": "'",
    "“": '"',
    "”": '"',
    "„": '"',
    "«": '"',
    "»": '"',
    "–": "-",
    "—": "-",
    "‐": "-",
    "‑": "-",
    "…": "...",
}
SOFT_HYPHEN = "­"
LINE_BREAK_HYPHENS = ("-", "‐", SOFT_HYPHEN)


@dataclass(frozen=True)
class NormalizedText:
    """Lowercased, whitespace-collapsed text; offsets[i] = source index of char i."""

    text: str
    offsets: List[int]

    def source_span(self, start: int, end: int) -> Tuple[int, int]:
        """
        Map a normalized span back to the source text

        Args:
            start (int): normalized start (inclusive)
            end (int): normalized end (exclusive, > start)
        Returns:
            Tuple[int, int]: source start and end (exclusive)
        """
        return self.offsets[start], self.offsets[end - 1] + 1


def line_break_end(text: str, index: int) -> int:
    """
    Find where a hyphen splitting a word across lines ends

    Args:
        text (str): source text
        index (int): index of a hyphen
    Returns:
        int: index after the hyphen and its line break, or -1 when not a line-break hyphen
    """
    if text[index] not in LINE_BREAK_HYPHENS or index == 0 or not text[index - 1].isalpha():
        return -1
    cursor = index + 1
    while cursor < len(text) and text[cursor] in " \t":
        cursor += 1
    if cursor >= len(text) or text[cursor] not in "\r\n":
        return -1
    while cursor < len(text) and text[cursor].isspace():
        cursor += 1
    return cursor


def normalize(text: str) -> NormalizedText:
    """
    Normalize a text for matching (case, ligatures, quotes, dashes, whitespace, hyphenation)

    Args:
        text (str): source text
    Returns:
        NormalizedText: normalized text with its offset map
    """
    chars: List[str] = []
    offsets: List[int] = []
    index = 0
    while index < len(text):
        char = text[index]
        joined_word_end = line_break_end(text, index)
        if joined_word_end != -1:
            index = joined_word_end
            continue
        if char.isspace():
            if chars and chars[-1] != " ":
                chars.append(" ")
                offsets.append(index)
            index += 1
            continue
        if char != SOFT_HYPHEN:
            for output in LIGATURES.get(char, EQUIVALENT_CHARS.get(char, char)).lower():
                chars.append(output)
                offsets.append(index)
        index += 1
    if chars and chars[-1] == " ":
        chars.pop()
        offsets.pop()
    return NormalizedText("".join(chars), offsets)
