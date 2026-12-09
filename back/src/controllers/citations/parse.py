"""Parse the citations an LLM writes: [12], [12-14], [12: "exact words"], [3; 5]."""

import re
from dataclasses import dataclass
from typing import List, Optional

CITATION_BRACKET = re.compile(r"[ \t]*\[([^\[\]\n]{1,500})\](?!\()")
CITATION_ITEM = re.compile(
    r"""^\s*S?(\d+)\s*(?:[-–]\s*S?(\d+))?\s*(?::?\s*["“„«]\s*(.+?)\s*["”»])?\s*$""",
    re.IGNORECASE,
)
ITEM_SEPARATORS = ";,"
OPENING_QUOTES = "\"“„«"
CLOSING_QUOTES = "\"”»"


@dataclass(frozen=True)
class CitationRef:
    """Cited sentences (1-based, inclusive) and optional verbatim quote inside them."""

    first: int
    last: int
    quote: Optional[str]


def split_items(content: str) -> List[str]:
    """
    Split a bracket content at ';' or ',' outside quotes

    Args:
        content (str): text between the brackets
    Returns:
        List[str]: items
    """
    items: List[str] = []
    current: List[str] = []
    in_quote = False
    for char in content:
        if char in ITEM_SEPARATORS and not in_quote:
            items.append("".join(current))
            current = []
            continue
        if char in OPENING_QUOTES and not in_quote:
            in_quote = True
        elif char in CLOSING_QUOTES and in_quote:
            in_quote = False
        current.append(char)
    items.append("".join(current))
    return items


def parse_item(item: str) -> Optional[CitationRef]:
    """
    Parse one citation item

    Args:
        item (str): "12", "12-14" or '12: "words"'
    Returns:
        Optional[CitationRef]: reference, None when the item is not a citation
    """
    match = CITATION_ITEM.match(item)
    if match is None:
        return None
    first = int(match.group(1))
    last = int(match.group(2)) if match.group(2) else first
    quote = match.group(3) or None
    return CitationRef(min(first, last), max(first, last), quote)


def parse_citations(content: str) -> Optional[List[CitationRef]]:
    """
    Parse a bracket content as a list of citations

    Args:
        content (str): text between the brackets
    Returns:
        Optional[List[CitationRef]]: references, None when any item is not a citation
    """
    references: List[CitationRef] = []
    for item in split_items(content):
        reference = parse_item(item)
        if reference is None:
            return None
        references.append(reference)
    return references
