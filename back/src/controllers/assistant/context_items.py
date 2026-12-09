"""Items the user can attach to a chat message: search them, then render them as prompt text."""

import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from controllers.assistant.read_tools import (
    contact_rows,
    mail_detail,
    mail_rows,
    project_rows,
    task_projects,
    task_rows,
)
from controllers.assistant.registry import ToolError
from db import get_db
from db.models import Contact, ContactProject, MailMessage, Project, Task
from utils import walk_files

ContextKind = Literal["task", "mail", "note", "contact", "project"]
CONTEXT_KINDS: tuple[ContextKind, ...] = ("task", "mail", "note", "contact", "project")
DEFAULT_SEARCH_LIMIT = 30
NOTE_FOLDER = "/notes/"
NOTE_SUFFIX = ".md"
MISSING_ITEM = "[This item no longer exists]"
DAY_LENGTH = len("YYYY-MM-DD")


@dataclass(frozen=True)
class ContextItem:
    """One search result of the attach picker."""

    kind: ContextKind
    ref: str
    title: str
    subtitle: str | None
    date: str | None


@dataclass(frozen=True)
class Attachment:
    """An item attached to a message (notes are attached as files instead)."""

    kind: ContextKind
    ref: str
    title: str


def day_text(value: object) -> str | None:
    """
    Day part of a date value

    Args:
        value (object): datetime, ISO text or None
    Returns:
        str | None: "YYYY-MM-DD", None when absent
    """
    return None if value is None else str(value)[:DAY_LENGTH]


def search_tasks(query: str | None, limit: int) -> list[ContextItem]:
    """
    Tasks matching the query, open ones first

    Args:
        query (str | None): text in the title or description
        limit (int): maximum items
    Returns:
        list[ContextItem]: tasks
    """
    return [
        ContextItem(
            "task",
            str(row["id"]),
            str(row["title"]),
            ", ".join(row["projects"]) or ("done" if row["completed"] else None),  # type: ignore[arg-type]
            day_text(row["due"]),
        )
        for row in task_rows(None, True, limit, query)
    ]


def search_mail(query: str | None, limit: int) -> list[ContextItem]:
    """
    Mail matching the query, newest first

    Args:
        query (str | None): text in the subject, sender or preview
        limit (int): maximum items
    Returns:
        list[ContextItem]: messages
    """
    return [
        ContextItem("mail", str(row["id"]), str(row["subject"] or "(no subject)"), str(row["from"]), day_text(row["date"]))
        for row in mail_rows(query, limit)
    ]


def note_paths() -> list[str]:
    """
    Every post-it (Markdown note), newest day first

    Returns:
        list[str]: note paths
    """
    return sorted(
        (path for path in walk_files() if NOTE_FOLDER in path and path.endswith(NOTE_SUFFIX)),
        reverse=True,
    )


def note_matches(path: str, query: str) -> bool:
    """
    Whether a note's name or text contains the query (case-insensitive)

    Args:
        path (str): note path
        query (str): text to look for
    Returns:
        bool: True on a match
    """
    needle = query.lower()
    if needle in Path(path).name.lower():
        return True
    try:
        return needle in Path(path).read_text(encoding="utf-8", errors="ignore").lower()
    except OSError:
        return False


def search_notes(query: str | None, limit: int) -> list[ContextItem]:
    """
    Post-its matching the query, newest first

    Args:
        query (str | None): text in the name or content
        limit (int): maximum items
    Returns:
        list[ContextItem]: notes (ref = file path)
    """
    matches = [path for path in note_paths() if not query or note_matches(path, query)]
    return [
        ContextItem("note", path, Path(path).stem, None, path.removeprefix("/shared/")[:DAY_LENGTH])
        for path in matches[:limit]
    ]


def search_contacts(query: str | None, limit: int) -> list[ContextItem]:
    """
    People matching the query

    Args:
        query (str | None): text in the name, email, company or role
        limit (int): maximum items
    Returns:
        list[ContextItem]: contacts
    """
    return [
        ContextItem(
            "contact",
            str(row["id"]),
            str(row["name"]),
            " · ".join(str(part) for part in (row["role"], row["company"], row["email"]) if part) or None,
            None,
        )
        for row in contact_rows(query, limit)
    ]


def search_projects(query: str | None, limit: int) -> list[ContextItem]:
    """
    Projects matching the query

    Args:
        query (str | None): text in the name or description
        limit (int): maximum items
    Returns:
        list[ContextItem]: projects (ref = name)
    """
    return [
        ContextItem("project", str(row["name"]), str(row["name"]), row["description"] or None, None)  # type: ignore[arg-type]
        for row in project_rows(query)[:limit]
    ]


SEARCHERS: dict[ContextKind, Callable[[str | None, int], list[ContextItem]]] = {
    "task": search_tasks,
    "mail": search_mail,
    "note": search_notes,
    "contact": search_contacts,
    "project": search_projects,
}


def search_items(kind: ContextKind, query: str | None, limit: int = DEFAULT_SEARCH_LIMIT) -> list[ContextItem]:
    """
    Search attachable items of one kind (an empty query lists recent or all items)

    Args:
        kind (ContextKind): item kind
        query (str | None): text to look for
        limit (int): maximum items
    Returns:
        list[ContextItem]: items
    """
    return SEARCHERS[kind]((query or "").strip() or None, limit)


def lines(title: str, fields: Iterable[tuple[str, object]]) -> str:
    """
    Write an attachment block: a header, then one "key: value" line per filled field

    Args:
        title (str): block header
        fields (Iterable[tuple[str, object]]): field names and values
    Returns:
        str: block text
    """
    body = "\n".join(f"{name}: {value}" for name, value in fields if value not in (None, "", []))
    return f"--- {title} ---\n{body}\n"


def render_task(ref: str) -> str:
    """
    Describe a task

    Args:
        ref (str): task id
    Returns:
        str: block text
    Raises:
        LookupError: when the task is gone
    """
    with get_db() as db:
        task = db.get(Task, ref)
        if task is None:
            raise LookupError(ref)
        fields = [
            ("Id", ref),
            ("Title", task.title),
            ("Description", task.description),
            ("Start", day_text(task.start_date)),
            ("Due", day_text(task.end_date)),
            ("Completed", day_text(task.completed)),
            ("Priority", task.priority),
            ("Projects", ", ".join(task_projects([ref]).get(ref, []))),
        ]
    return lines("Task", fields)


def render_mail(ref: str) -> str:
    """
    Describe a mail with its body

    Args:
        ref (str): mail id
    Returns:
        str: block text
    Raises:
        LookupError: when the mail is gone
    """
    try:
        detail = mail_detail(ref)
    except ToolError as error:
        raise LookupError(ref) from error
    return lines("Mail", [("Id", ref), *((key.capitalize(), value) for key, value in detail.items())])


def render_contact(ref: str) -> str:
    """
    Describe a person with their notes and projects

    Args:
        ref (str): contact id
    Returns:
        str: block text
    Raises:
        LookupError: when the contact is gone
    """
    with get_db() as db:
        contact = db.get(Contact, ref)
        if contact is None:
            raise LookupError(ref)
        projects = [str(link.project_name) for link in db.query(ContactProject).filter_by(contact_id=ref).all()]
        fields = [
            ("Id", ref),
            ("Name", contact.name),
            ("Email", contact.email),
            ("Phone", contact.phone),
            ("Company", contact.company),
            ("Role", contact.role),
            ("Description", contact.description),
            ("Projects", ", ".join(projects)),
            ("Notes", contact.notes),
        ]
    return lines("Person", fields)


def todo_text(raw: str | None) -> str:
    """
    Turn a stored project to-do list into checkbox lines

    Args:
        raw (str | None): JSON list of {"Done", "Task"}
    Returns:
        str: one "[x] task" line per item, empty when unreadable
    """
    try:
        items = json.loads(raw or "[]")
    except json.JSONDecodeError:
        return ""
    if not isinstance(items, list):
        return ""
    return "\n".join(
        f"[{'x' if item.get('Done') else ' '}] {item.get('Task', '')}" for item in items if isinstance(item, dict)
    )


def render_project(ref: str) -> str:
    """
    Describe a project with its notes and to-do list

    Args:
        ref (str): project name
    Returns:
        str: block text
    Raises:
        LookupError: when the project is gone
    """
    with get_db() as db:
        project = db.get(Project, ref)
        if project is None:
            raise LookupError(ref)
        fields = [
            ("Name", project.name),
            ("Description", project.description),
            ("Notes", project.notes),
            ("To do", "\n" + todo if (todo := todo_text(project.todo)) else ""),
        ]
    return lines("Project", fields)


RENDERERS: dict[ContextKind, Callable[[str], str]] = {
    "task": render_task,
    "mail": render_mail,
    "contact": render_contact,
    "project": render_project,
}


ATTACHED_HEADER = "--- Attached items (content not included: read_item reads one) ---"


def reference_lines(files: Iterable[str], attachments: Iterable[Attachment]) -> str:
    """
    List attached files and items by reference only (the assistant reads them with a tool)

    Args:
        files (Iterable[str]): attached file paths
        attachments (Iterable[Attachment]): attached items
    Returns:
        str: block text, empty when nothing is attached
    """
    rows = [f"- file:{path} ({Path(path).name})" for path in files]
    rows += [f"- {item.kind}:{item.ref} ({item.title})" for item in attachments]
    return f"{ATTACHED_HEADER}\n" + "\n".join(rows) + "\n" if rows else ""


def render_attachment(attachment: Attachment) -> str:
    """
    Write an attached item as prompt text, read fresh from the database

    Args:
        attachment (Attachment): attached item
    Returns:
        str: block text (a short notice when the item was deleted or the kind is not renderable)
    """
    renderer = RENDERERS.get(attachment.kind)
    if renderer is None:
        return f"--- {attachment.title} ---\n{MISSING_ITEM}\n"
    try:
        return renderer(attachment.ref)
    except LookupError:
        return f"--- {attachment.kind.capitalize()}: {attachment.title} ---\n{MISSING_ITEM}\n"


def item_title(kind: ContextKind, ref: str) -> str:
    """
    Title of a task, mail, person or project, checking it exists

    Args:
        kind (ContextKind): item kind (not "note": notes are files)
        ref (str): task id, mail id, contact id or project name
    Returns:
        str: title
    Raises:
        LookupError: when the item does not exist
    """
    models: dict[ContextKind, tuple[type, str]] = {
        "task": (Task, "title"),
        "mail": (MailMessage, "subject"),
        "contact": (Contact, "name"),
        "project": (Project, "name"),
    }
    if kind not in models:
        raise LookupError(kind)
    model, column = models[kind]
    with get_db() as db:
        row = db.get(model, ref)
        if row is None or getattr(row, "trashed_at", None) is not None:
            raise LookupError(ref)
        return str(getattr(row, column) or ref)


def parse_attachments(raw: str | None) -> list[Attachment]:
    """
    Read the attachments stored with a message

    Args:
        raw (str | None): JSON list of {"kind", "ref", "title"}
    Returns:
        list[Attachment]: valid attachments
    """
    try:
        items = json.loads(raw or "[]")
    except json.JSONDecodeError:
        return []
    if not isinstance(items, list):
        return []
    return [
        Attachment(item["kind"], str(item["ref"]), str(item.get("title") or item["ref"]))
        for item in items
        if isinstance(item, dict) and item.get("kind") in CONTEXT_KINDS and item.get("ref")
    ]
