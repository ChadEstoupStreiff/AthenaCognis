"""read_item: the content of any file, post-it, mail, task, person or project, given as "kind:ref"."""

from collections.abc import Mapping

from controllers.assistant.chat_context import FILE_KIND, ITEM_FORMAT, parse_token
from controllers.assistant.context_items import MISSING_ITEM, Attachment, render_attachment
from controllers.assistant.read_tools import NO_TEXT, shared_file
from controllers.assistant.registry import START_PARAM, Tool, ToolArgs, ToolError, ToolParam, paged_text
from utils import read_content

READ_TOOL_NAME = "read_item"
MAIL_KIND = "mail"
NOTE_KIND = "note"
MEETING_KIND = "meeting"
# Kinds whose content comes from outside the app (a mail's sender, a file's author).
OUTSIDE_KINDS = frozenset({FILE_KIND, MAIL_KIND, MEETING_KIND})


def file_page(path: str, start: int) -> str:
    """
    One page of a library file's text, with its summary, notes, projects and tags

    Args:
        path (str): library file
        start (int): first character of the page
    Returns:
        str: page with its position
    """
    text = read_content(path, include_note=True, include_projects=True, include_tags=True, include_summary=True)
    return paged_text(text or NO_TEXT, start, f"File: {path}")


def read_item(args: ToolArgs) -> str:
    """
    Read one item: files, post-its and meetings page by page, mail, tasks, people and projects in full

    Args:
        args (ToolArgs): item, start
    Returns:
        str: item content
    Raises:
        ToolError: when the item is malformed or does not exist
    """
    kind, ref = parse_token(args.required_text("item"))
    if kind == FILE_KIND:
        return file_page(str(shared_file(ref)), max(0, args.integer("start", 0)))
    block = render_attachment(Attachment(kind, ref, ref))  # type: ignore[arg-type]
    if MISSING_ITEM in block:
        raise ToolError(f"No {kind} '{ref}'. {ITEM_FORMAT}")
    return paged_text(block, max(0, args.integer("start", 0))) if kind == MEETING_KIND else block


def reads_outside_content(arguments: Mapping[str, object]) -> bool:
    """
    Whether a read_item call returned outside content (a mail or a file)

    Args:
        arguments (Mapping[str, object]): call arguments
    Returns:
        bool: True for mail and files
    """
    kind = str(arguments.get("item", "")).partition(":")[0].strip()
    return kind in OUTSIDE_KINDS or kind == NOTE_KIND


ITEM_TOOLS = (
    Tool(
        READ_TOOL_NAME,
        "Read the content of a file, post-it, mail, task, person, project or meeting (AI notes + transcript). "
        "Attached items are listed by reference only: read them with this when their content matters. "
        f"Files and meetings come page by page. {ITEM_FORMAT}",
        read_item,
        (ToolParam("item", "string", 'item as "kind:ref", e.g. "mail:<id>"', required=True), START_PARAM),
        group="conversation",
        taints=reads_outside_content,
    ),
)
