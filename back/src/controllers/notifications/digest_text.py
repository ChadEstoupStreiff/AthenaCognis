"""Plain-text helpers shared by the morning digest sections."""

MAX_LISTED = 5
INDENT = "   "
BULLET = f"{INDENT}• "
ELLIPSIS = "…"


def shorten(text: str, limit: int) -> str:
    """
    Cut a text to a length, with an ellipsis when cut

    Args:
        text (str): text
        limit (int): longest length
    Returns:
        str: text on one line, at most `limit` characters
    """
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + ELLIPSIS


def more_line(total: int, shown: int, what: str) -> list[str]:
    """
    Line telling how many items were not listed

    Args:
        total (int): items in all
        shown (int): items listed
        what (str): item name
    Returns:
        list[str]: one line, or none when everything was listed
    """
    hidden = total - shown
    return [f"{INDENT}+{hidden} more {what}"] if hidden > 0 else []
