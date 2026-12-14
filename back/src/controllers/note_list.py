"""Post-it list: Markdown files of /shared/<date>/<folder>, newest first, paged."""

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Iterator, List

SHARED_ROOT = Path("/shared")
NOTE_EXTENSION = ".md"
DEFAULT_PAGE_SIZE = 25
MAX_PAGE_SIZE = 500


@dataclass(frozen=True)
class NotePage:
    """One page of the post-it list."""

    paths: List[str]
    has_more: bool

    def to_json(self) -> dict[str, object]:
        """
        Serialize the page for the API

        Returns:
            dict[str, object]: {"paths", "has_more"}
        """
        return {"paths": self.paths, "has_more": self.has_more}


def is_day_folder(folder: Path) -> bool:
    """
    Whether a folder is a /shared/<YYYY-MM-DD> day folder

    Args:
        folder (Path): candidate folder
    Returns:
        bool: True for an ISO-dated directory
    """
    if not folder.is_dir():
        return False
    try:
        date.fromisoformat(folder.name)
    except ValueError:
        return False
    return True


def is_hidden(path: Path) -> bool:
    """
    Whether a file or folder is an internal artefact (name starting with a dot)

    Args:
        path (Path): file or folder
    Returns:
        bool: True for hidden entries
    """
    return path.name.startswith(".")


def day_notes(day: Path) -> List[Path]:
    """
    Markdown files directly inside the folders of a day (uploads, notes, ...)

    Args:
        day (Path): /shared/<date> folder
    Returns:
        List[Path]: notes, any folder (note assets, one level deeper, are skipped)
    """
    return [
        note
        for folder in day.iterdir()
        if folder.is_dir() and not is_hidden(folder)
        for note in folder.iterdir()
        if note.is_file() and not is_hidden(note) and note.suffix.lower() == NOTE_EXTENSION
    ]


def iter_note_paths(shared_root: Path = SHARED_ROOT) -> Iterator[Path]:
    """
    Yield Markdown files of every folder, newest day first, newest name first inside a day

    Args:
        shared_root (Path): root of user files
    Returns:
        Iterator[Path]: note files
    """
    if not shared_root.is_dir():
        return
    days = sorted((day for day in shared_root.iterdir() if is_day_folder(day)), reverse=True)
    for day in days:
        yield from sorted(day_notes(day), key=lambda note: note.name, reverse=True)


def matches_query(note: Path, tokens: List[str]) -> bool:
    """
    Whether the note's day or name contains every search word (case-insensitive)

    Args:
        note (Path): note file
        tokens (List[str]): lowercase search words
    Returns:
        bool: True when every word matches
    """
    haystack = f"{note.parent.parent.name} {note.name}".lower()
    return all(token in haystack for token in tokens)


def list_notes(
    query: str = "",
    offset: int = 0,
    limit: int = DEFAULT_PAGE_SIZE,
    excluded: frozenset[str] = frozenset(),
    shared_root: Path = SHARED_ROOT,
) -> NotePage:
    """
    Page of notes matching a search, newest first

    Args:
        query (str): search words matched against day and name
        offset (int): matching notes to skip
        limit (int): page size
        excluded (frozenset[str]): paths left out (pinned notes)
        shared_root (Path): root of user files
    Returns:
        NotePage: paths of the page and whether more follow
    Raises:
        ValueError: negative offset or limit outside 1..MAX_PAGE_SIZE
    """
    if offset < 0:
        raise ValueError(f"Invalid offset {offset}.")
    if not 1 <= limit <= MAX_PAGE_SIZE:
        raise ValueError(f"Invalid limit {limit}: expected 1 to {MAX_PAGE_SIZE}.")
    tokens = query.lower().split()
    paths: List[str] = []
    skipped = 0
    for note in iter_note_paths(shared_root):
        path = str(note)
        if path in excluded or not matches_query(note, tokens):
            continue
        if skipped < offset:
            skipped += 1
            continue
        if len(paths) == limit:
            return NotePage(paths=paths, has_more=True)
        paths.append(path)
    return NotePage(paths=paths, has_more=False)
