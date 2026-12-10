"""Conversation context the assistant can read and edit: files, tasks, mail, people, projects."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal

from controllers.assistant.context_items import (
    CONTEXT_KINDS,
    Attachment,
    item_title,
    parse_attachments,
)
from controllers.assistant.read_tools import shared_file
from controllers.assistant.registry import Tool, ToolArgs, ToolError, ToolParam
from db import get_db
from db.models import ChatMessage

AddedBy = Literal["user", "assistant"]
FILE_KIND = "file"
NOTE_KIND = "note"
USER_FILE_SOURCE = "manual"
AGENT_FILE_SOURCE = "agent"
TOKEN_SEPARATOR = ":"
ITEM_FORMAT = 'Items are "kind:ref": file:<path>, task:<id>, mail:<id>, contact:<id>, project:<name>, meeting:<id>, calendar:<id>.'

HistoryMessage = Mapping[str, object]


@dataclass(frozen=True)
class ContextEntry:
    """One item in the conversation context."""

    kind: str
    ref: str
    title: str
    added_by: AddedBy


def parse_token(token: str) -> tuple[str, str]:
    """
    Split a "kind:ref" item (post-its count as files)

    Args:
        token (str): item written by the model
    Returns:
        tuple[str, str]: kind, ref
    Raises:
        ToolError: when the kind is unknown or the ref is empty
    """
    kind, _sep, ref = token.partition(TOKEN_SEPARATOR)
    kind = FILE_KIND if kind.strip() == NOTE_KIND else kind.strip()
    if kind != FILE_KIND and kind not in CONTEXT_KINDS or not ref.strip():
        raise ToolError(f"Bad item '{token}'. {ITEM_FORMAT}")
    return kind, ref.strip()


def stored_files(message: HistoryMessage) -> list[tuple[str, str]]:
    """
    Files stored on a message with their source

    Args:
        message (HistoryMessage): stored message
    Returns:
        list[tuple[str, str]]: (path, source); plain paths count as user files
    """
    try:
        raw = json.loads(str(message.get("files") or "[]"))
    except json.JSONDecodeError:
        return []
    return [
        (item, USER_FILE_SOURCE) if isinstance(item, str) else (str(item.get("path")), str(item.get("source")))
        for item in raw
        if isinstance(item, (str, dict))
    ]


def history_entries(history: Sequence[HistoryMessage]) -> list[ContextEntry]:
    """
    Items attached by the user or added by the assistant in earlier turns (search hits excluded)

    Args:
        history (Sequence[HistoryMessage]): stored messages, oldest first
    Returns:
        list[ContextEntry]: items, first occurrence kept
    """
    entries: dict[tuple[str, str], ContextEntry] = {}
    for message in history:
        added_by: AddedBy = "user" if message.get("user") == "user" else "assistant"
        wanted_source = USER_FILE_SOURCE if added_by == "user" else AGENT_FILE_SOURCE
        for path, source in stored_files(message):
            if source == wanted_source:
                entries.setdefault((FILE_KIND, path), ContextEntry(FILE_KIND, path, Path(path).name, added_by))
        for item in parse_attachments(message.get("attachments")):  # type: ignore[arg-type]
            entries.setdefault((item.kind, item.ref), ContextEntry(item.kind, item.ref, item.title, added_by))
    return list(entries.values())


class ChatContext:
    """Context of one conversation during one answer: what it holds, what the assistant changes."""

    def __init__(self, chat_id: str, history: Sequence[HistoryMessage]) -> None:
        """
        Load the context from the stored messages

        Args:
            chat_id (str): session id
            history (Sequence[HistoryMessage]): stored messages, oldest first
        Returns:
            None
        """
        self.chat_id = chat_id
        self._earlier = history_entries(history)
        self.files: list[str] = []
        self.attachments: list[Attachment] = []
        self.removed: set[tuple[str, str]] = set()

    def entries(self) -> list[ContextEntry]:
        """
        Every item in the context now

        Returns:
            list[ContextEntry]: earlier items still there, then items added during this answer
        """
        earlier = [entry for entry in self._earlier if (entry.kind, entry.ref) not in self.removed]
        added = [ContextEntry(FILE_KIND, path, Path(path).name, "assistant") for path in self.files]
        added += [ContextEntry(item.kind, item.ref, item.title, "assistant") for item in self.attachments]
        return earlier + added

    def has(self, kind: str, ref: str) -> bool:
        """
        Whether an item is in the context

        Args:
            kind (str): item kind
            ref (str): item ref
        Returns:
            bool: True when present
        """
        return any(entry.kind == kind and entry.ref == ref for entry in self.entries())

    def add(self, token: str) -> str:
        """
        Add an item, checking it exists

        Args:
            token (str): "kind:ref"
        Returns:
            str: what happened
        Raises:
            ToolError: when the item is malformed or does not exist
        """
        kind, ref = parse_token(token)
        if kind == FILE_KIND:
            ref = str(shared_file(ref))
        if self.has(kind, ref):
            return f"{kind}:{ref} is already in the context."
        self.removed.discard((kind, ref))
        if kind == FILE_KIND:
            self.files.append(ref)
            return f"Added file {Path(ref).name}."
        try:
            title = item_title(kind, ref)  # type: ignore[arg-type]
        except LookupError as error:
            raise ToolError(f"No {kind} '{ref}'. Look it up first to get its id.") from error
        self.attachments.append(Attachment(kind, ref, title))  # type: ignore[arg-type]
        return f"Added {kind} {title}."

    def remove(self, token: str) -> str:
        """
        Remove an item the assistant added (items attached by the user stay)

        Args:
            token (str): "kind:ref"
        Returns:
            str: what happened
        Raises:
            ToolError: when the item is malformed, absent, or attached by the user
        """
        kind, ref = parse_token(token)
        if kind == FILE_KIND and ref in self.files:
            self.files.remove(ref)
            return f"Removed file {Path(ref).name}."
        added = next((item for item in self.attachments if (item.kind, item.ref) == (kind, ref)), None)
        if added is not None:
            self.attachments.remove(added)
            return f"Removed {kind} {added.title}."
        earlier = next((entry for entry in self._earlier if (entry.kind, entry.ref) == (kind, ref)), None)
        if earlier is None or (kind, ref) in self.removed:
            raise ToolError(f"{kind}:{ref} is not in the context.")
        if earlier.added_by == "user":
            raise ToolError("The user attached this item; ask the user to remove it.")
        self.removed.add((kind, ref))
        return f"Removed {kind} {earlier.title}."

    def tools(self) -> tuple[Tool, Tool]:
        """
        The two context tools, bound to this conversation

        Returns:
            tuple[Tool, Tool]: get_chat_context, edit_chat_context
        """
        return (
            Tool(
                "get_chat_context",
                "List the items kept in this conversation's context (attached by the user or added by you).",
                self._get_tool,
                group="conversation",
            ),
            Tool(
                "edit_chat_context",
                "Add items to this conversation's context so their content stays available in later turns, "
                f"or remove items you added. {ITEM_FORMAT}",
                self._edit_tool,
                (
                    ToolParam("add", "string[]", "items to add"),
                    ToolParam("remove", "string[]", "items you added that are no longer useful"),
                ),
                group="conversation",
            ),
        )

    def _get_tool(self, args: ToolArgs) -> list[dict[str, object]]:
        """
        Handler of get_chat_context

        Args:
            args (ToolArgs): unused
        Returns:
            list[dict[str, object]]: items
        """
        return [asdict(entry) for entry in self.entries()]

    def _edit_tool(self, args: ToolArgs) -> str:
        """
        Handler of edit_chat_context: apply every add and remove, reporting each one

        Args:
            args (ToolArgs): add, remove
        Returns:
            str: one line per item
        Raises:
            ToolError: when nothing was asked
        """
        changes = [(self.add, token) for token in args.strings("add")]
        changes += [(self.remove, token) for token in args.strings("remove")]
        if not changes:
            raise ToolError("Give items in 'add' or 'remove'.")
        report = []
        for apply, token in changes:
            try:
                report.append(apply(token))
            except ToolError as error:
                report.append(f"{token}: {error}")
        return "\n".join(report)

    def persisted_files(self) -> list[dict[str, str]]:
        """
        Files added during this answer, as stored on the answer

        Returns:
            list[dict[str, str]]: {"path", "source": "agent"} per file
        """
        return [{"path": path, "source": AGENT_FILE_SOURCE} for path in self.files]

    def persisted_attachments(self) -> list[dict[str, str]]:
        """
        Items added during this answer, as stored on the answer

        Returns:
            list[dict[str, str]]: {"kind", "ref", "title"} per item
        """
        return [asdict(item) for item in self.attachments]

    def apply_removals(self) -> None:
        """
        Drop removed items from the earlier answers that added them

        Returns:
            None
        """
        if not self.removed:
            return
        with get_db() as db:
            answers = db.query(ChatMessage).filter(ChatMessage.session_id == self.chat_id, ChatMessage.user != "user")
            for message in answers.all():
                message.files = self._without_removed_files(message.files)
                message.attachments = self._without_removed_attachments(message.attachments)
            db.commit()

    def _without_removed_files(self, raw: str | None) -> str | None:
        """
        Stored files of an answer without the removed ones

        Args:
            raw (str | None): stored JSON
        Returns:
            str | None: JSON, None when empty
        """
        kept = [
            {"path": path, "source": source}
            for path, source in stored_files({"files": raw})
            if not (source == AGENT_FILE_SOURCE and (FILE_KIND, path) in self.removed)
        ]
        return json.dumps(kept) if kept else None

    def _without_removed_attachments(self, raw: str | None) -> str | None:
        """
        Stored attachments of an answer without the removed ones

        Args:
            raw (str | None): stored JSON
        Returns:
            str | None: JSON, None when empty
        """
        kept = [asdict(item) for item in parse_attachments(raw) if (item.kind, item.ref) not in self.removed]
        return json.dumps(kept) if kept else None
