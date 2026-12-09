"""Notes tools: search, read, create and extend post-its (Markdown files in <day>/notes/)."""

import re
from datetime import date
from pathlib import Path

from controllers.assistant import context_items
from controllers.assistant.read_tools import SHARED_ROOT, bounded
from controllers.assistant.registry import START_PARAM, Tool, ToolArgs, ToolError, ToolParam, paged_text
from controllers.note_history import NoteHistory

NOTES_FOLDER = "notes"
NOTE_SUFFIX = ".md"
DEFAULT_NOTE_LIMIT = 15
MAX_NOTE_LIMIT = 50
NOTE_PREVIEW_CHARS = 200
MAX_NOTE_CHARS = 20000
MAX_TITLE_CHARS = 120
EMPTY_NOTE = "[Empty note]"
UNSAFE_NAME_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')

JsonRow = dict[str, object]


def note_path(raw_path: str) -> Path:
    """
    Resolve a note path given by the model

    Args:
        raw_path (str): absolute path, or relative to the library root
    Returns:
        Path: existing note inside a notes folder
    Raises:
        ToolError: when the path is not an existing note
    """
    root = SHARED_ROOT.resolve()
    candidate = Path(raw_path)
    resolved = (candidate if candidate.is_absolute() else root / candidate).resolve()
    is_note = resolved.suffix == NOTE_SUFFIX and resolved.parent.name == NOTES_FOLDER
    if root not in resolved.parents or not is_note or not resolved.is_file():
        raise ToolError(f"No note at '{raw_path}'. Use search_notes to find paths.")
    return resolved


def preview(path: str) -> str:
    """
    First characters of a note, on one line

    Args:
        path (str): note path
    Returns:
        str: preview
    """
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return " ".join(text.split())[:NOTE_PREVIEW_CHARS]


def search_notes(args: ToolArgs) -> list[JsonRow]:
    """
    Find post-its by name or content, newest first

    Args:
        args (ToolArgs): query, limit
    Returns:
        list[JsonRow]: path, title, day and preview
    """
    limit = bounded(args.integer("limit", DEFAULT_NOTE_LIMIT), MAX_NOTE_LIMIT)
    return [
        {"path": item.ref, "title": item.title, "day": item.date, "preview": preview(item.ref)}
        for item in context_items.search_notes(args.text("query"), limit)
    ]


def read_note(args: ToolArgs) -> str:
    """
    Read one page of a post-it's Markdown

    Args:
        args (ToolArgs): path, start
    Returns:
        str: note page with its position
    """
    path = note_path(args.required_text("path"))
    text = path.read_text(encoding="utf-8", errors="replace")
    return paged_text(text or EMPTY_NOTE, max(0, args.integer("start", 0)), f"Note: {path}")


def note_file_name(title: str) -> str:
    """
    Turn a title into a safe file name

    Args:
        title (str): note title
    Returns:
        str: "<title>.md"
    Raises:
        ToolError: when nothing usable is left
    """
    name = UNSAFE_NAME_CHARS.sub("-", title).strip(" .-")[:MAX_TITLE_CHARS]
    if not name:
        raise ToolError("Give the note a title with letters or digits.")
    return f"{name}{NOTE_SUFFIX}"


def checked_text(text: str) -> str:
    """
    Refuse oversized note text

    Args:
        text (str): Markdown
    Returns:
        str: same text
    Raises:
        ToolError: when longer than MAX_NOTE_CHARS
    """
    if len(text) > MAX_NOTE_CHARS:
        raise ToolError(f"Note text is limited to {MAX_NOTE_CHARS} characters.")
    return text


def create_note(args: ToolArgs) -> JsonRow:
    """
    Create a post-it dated today

    Args:
        args (ToolArgs): title, content
    Returns:
        JsonRow: path of the new note
    Raises:
        ToolError: when a note with this title already exists today
    """
    title = args.required_text("title")
    content = checked_text(args.required_text("content"))
    folder = SHARED_ROOT / date.today().isoformat() / NOTES_FOLDER
    path = folder / note_file_name(title)
    if path.exists():
        raise ToolError(f"A note '{path.name}' already exists today; use append_note.")
    folder.mkdir(parents=True, exist_ok=True)
    body = content if content.lstrip().startswith("#") else f"# {title}\n\n{content}"
    path.write_text(body.rstrip() + "\n", encoding="utf-8")
    return {"path": str(path), "where": "Notes page"}


def append_note(args: ToolArgs) -> JsonRow:
    """
    Add text at the end of a post-it (the previous version is kept in its history)

    Args:
        args (ToolArgs): path, text
    Returns:
        JsonRow: path and new length
    """
    path = note_path(args.required_text("path"))
    addition = checked_text(args.required_text("text"))
    current = path.read_text(encoding="utf-8", errors="replace")
    checked_text(current + addition)
    NoteHistory().snapshot(path, force=True)
    separator = "" if not current or current.endswith("\n\n") else ("\n" if current.endswith("\n") else "\n\n")
    path.write_text(f"{current}{separator}{addition.rstrip()}\n", encoding="utf-8")
    return {"path": str(path), "characters": path.stat().st_size}


def edit_note(args: ToolArgs) -> JsonRow:
    """
    Replace one exact passage of a post-it (the previous version is kept in its history)

    Args:
        args (ToolArgs): path, old_text, new_text
    Returns:
        JsonRow: path and new length
    Raises:
        ToolError: when the passage is missing or found more than once
    """
    path = note_path(args.required_text("path"))
    old_text = args.required_text("old_text")
    new_text = checked_text(args.text("new_text") or "")
    current = path.read_text(encoding="utf-8", errors="replace")
    count = current.count(old_text)
    if count != 1:
        found = "not found" if count == 0 else f"found {count} times"
        raise ToolError(f"old_text is {found}; read_note and copy one exact, unique passage.")
    updated = checked_text(current.replace(old_text, new_text, 1))
    NoteHistory().snapshot(path, force=True)
    path.write_text(updated, encoding="utf-8")
    return {"path": str(path), "characters": len(updated)}


NOTE_TOOLS = (
    Tool(
        "search_notes",
        "Find the user's post-its (Markdown notes) by title or content, newest first.",
        search_notes,
        (
            ToolParam("query", "string", "text to look for (empty: latest notes)"),
            ToolParam("limit", "integer", f"maximum notes (default {DEFAULT_NOTE_LIMIT})"),
        ),
        group="notes",
    ),
    Tool(
        "read_note",
        "Read the Markdown of a post-it, page by page.",
        read_note,
        (ToolParam("path", "string", "note path from search_notes", required=True), START_PARAM),
        group="notes",
    ),
    Tool(
        "create_note",
        "Create a post-it dated today (meeting notes, summaries, research results). Markdown.",
        create_note,
        (
            ToolParam("title", "string", "note title (also its file name)", required=True),
            ToolParam("content", "string", "Markdown text", required=True),
        ),
        writes=True,
        group="notes",
    ),
    Tool(
        "append_note",
        "Add Markdown at the end of an existing post-it; the previous version stays in its history.",
        append_note,
        (
            ToolParam("path", "string", "note path from search_notes", required=True),
            ToolParam("text", "string", "Markdown to add", required=True),
        ),
        writes=True,
        group="notes",
    ),
    Tool(
        "edit_note",
        "Change a post-it: replace one exact passage (copied from read_note) with new text; empty new_text deletes it.",
        edit_note,
        (
            ToolParam("path", "string", "note path from search_notes", required=True),
            ToolParam("old_text", "string", "exact passage to replace, found once in the note", required=True),
            ToolParam("new_text", "string", "replacement text (empty to delete the passage)"),
        ),
        writes=True,
        group="notes",
    ),
)
