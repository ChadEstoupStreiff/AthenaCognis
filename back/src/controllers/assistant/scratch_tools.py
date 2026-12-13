"""Temporary files (Markdown written by the assistant, PDFs it made): read, attached to mail, kept in context or saved to the library."""

import logging
import shutil
import time
import uuid
from datetime import date
from pathlib import Path

from controllers.assistant.library_tools import (
    MARKDOWN_SUFFIX,
    register_new_file,
    safe_name,
)
from controllers.assistant.read_tools import SHARED_ROOT, shared_file
from controllers.assistant.registry import Tool, ToolArgs, ToolError, ToolParam
from utils import ASSISTANT_FILES_FOLDER

TEMP_FILE_DAYS = 14
SECONDS_PER_DAY = 24 * 60 * 60
MAX_TEMP_FILE_CHARS = 200_000
LIBRARY_FOLDER = "assistant"
USAGE_HINT = (
    "Use this path with read_file, edit_chat_context (file:<path>), draft_mail / update_mail_draft attachments, "
    "or save_temp_file_to_library to keep it."
)

JsonRow = dict[str, object]

logger = logging.getLogger(__name__)


def temp_root() -> Path:
    """
    Folder holding the temporary files (hidden from the library)

    Returns:
        Path: folder under the library root
    """
    return SHARED_ROOT / ASSISTANT_FILES_FOLDER


def markdown_name(name: str) -> str:
    """
    Turn a wanted name into a safe Markdown file name

    Args:
        name (str): name, ".md" optional
    Returns:
        str: file name ending in ".md"
    Raises:
        ToolError: when nothing usable is left
    """
    stem = name[: -len(MARKDOWN_SUFFIX)] if name.lower().endswith(MARKDOWN_SUFFIX) else name
    return f"{safe_name(stem)}{MARKDOWN_SUFFIX}"


def purge_old_temp_files(now: float | None = None) -> int:
    """
    Remove temporary files older than TEMP_FILE_DAYS

    Args:
        now (Optional[float]): current epoch seconds, None = now
    Returns:
        int: removed folders
    """
    root = temp_root()
    if not root.is_dir():
        return 0
    cutoff = (now if now is not None else time.time()) - TEMP_FILE_DAYS * SECONDS_PER_DAY
    old = [folder for folder in root.iterdir() if folder.is_dir() and folder.stat().st_mtime < cutoff]
    for folder in old:
        shutil.rmtree(folder, ignore_errors=True)
    if old:
        logger.info("ASSISTANT >> Removed %d old temporary files", len(old))
    return len(old)


def temp_file(raw_path: str) -> Path:
    """
    Resolve a path given by the model to an existing temporary file

    Args:
        raw_path (str): path returned by create_temp_file
    Returns:
        Path: resolved file
    Raises:
        ToolError: when the path is not a temporary file
    """
    path = shared_file(raw_path)
    if temp_root().resolve() not in path.parents:
        raise ToolError(f"'{raw_path}' is not a temporary file; give a path returned by create_temp_file.")
    return path


def new_temp_path(file_name: str) -> Path:
    """
    Reserve a temporary file path in a folder of its own (old temporary files purged first)

    Args:
        file_name (str): safe file name
    Returns:
        Path: path to write
    """
    purge_old_temp_files()
    folder = temp_root() / uuid.uuid4().hex
    folder.mkdir(parents=True)
    return folder / file_name


def library_name(name: str | None, source: Path) -> str:
    """
    Name a temporary file in the library, keeping its type

    Args:
        name (str | None): wanted name, None for the temporary file's name
        source (Path): temporary file
    Returns:
        str: file name
    Raises:
        ToolError: when the name is unusable
    """
    if not name:
        return source.name
    if source.suffix.lower() == MARKDOWN_SUFFIX:
        return markdown_name(name)
    stem = name[: -len(source.suffix)] if name.lower().endswith(source.suffix.lower()) else name
    return f"{safe_name(stem)}{source.suffix}"


def create_temp_file(args: ToolArgs) -> JsonRow:
    """
    Write a temporary Markdown file and return its path

    Args:
        args (ToolArgs): name, content
    Returns:
        JsonRow: path, size and how to use it
    Raises:
        ToolError: when the content is too long or the name unusable
    """
    content = args.required_text("content")
    if len(content) > MAX_TEMP_FILE_CHARS:
        raise ToolError(f"Content above {MAX_TEMP_FILE_CHARS} characters; split it into several files.")
    path = new_temp_path(markdown_name(args.required_text("name")))
    path.write_text(f"{content}\n", encoding="utf-8")
    return {"path": str(path), "bytes": path.stat().st_size, "kept_days": TEMP_FILE_DAYS, "use": USAGE_HINT}


def save_temp_file_to_library(args: ToolArgs) -> JsonRow:
    """
    Copy a temporary file into today's library folder, so it gets summarized and indexed

    Args:
        args (ToolArgs): path, name, folder
    Returns:
        JsonRow: saved path
    Raises:
        ToolError: when the source is not a temporary file or the target already exists
    """
    source = temp_file(args.required_text("path"))
    name = args.text("name")
    folder = SHARED_ROOT / date.today().isoformat() / safe_name(args.text("folder") or LIBRARY_FOLDER)
    target = folder / library_name(name, source)
    if target.exists():
        raise ToolError(f"'{target}' already exists; pick another name.")
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
    register_new_file(target)
    return {"path": str(target), "where": "Library"}


SCRATCH_TOOLS = (
    Tool(
        "create_temp_file",
        "Write a temporary Markdown file (report, summary, minutes, per-person notes…) and get its path. "
        f"The file can then be read, attached to a mail draft, added to the conversation context or saved to "
        f"the library. Not shown in the library; deleted after {TEMP_FILE_DAYS} days.",
        create_temp_file,
        (
            ToolParam("name", "string", "file name, '.md' optional (e.g. 'Meeting notes - Alice')", required=True),
            ToolParam("content", "string", "Markdown text of the file", required=True),
        ),
        group="files",
    ),
    Tool(
        "save_temp_file_to_library",
        "Keep a temporary file made with create_temp_file or make_meeting_pdf: copy it into the user's library, where it is "
        "summarized and becomes searchable.",
        save_temp_file_to_library,
        (
            ToolParam("path", "string", "path returned by create_temp_file or make_meeting_pdf", required=True),
            ToolParam("name", "string", "file name (default: the temporary file's name)"),
            ToolParam("folder", "string", f"library folder under today's date (default: {LIBRARY_FOLDER})"),
        ),
        writes=True,
        group="files",
    ),
)
