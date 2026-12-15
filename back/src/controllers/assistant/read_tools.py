"""Read-only assistant tools: library, projects, tasks, time, people, mail and the user's About me."""

from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import or_

from controllers.assistant.config import load_config
from controllers.contact_emails import email_search, emails_by_contact
from controllers.assistant.registry import START_PARAM, Tool, ToolArgs, ToolError, ToolParam, always_taints, paged_text
from controllers.FileManager import FileManager
from controllers.SummarizeManager import SummarizeManager
from db import get_db
from db.models import Contact, MailMessage, Project, Task, TaskProject
from utils import read_content
from views.calendar import search_calendar_records
from views.settings import get_setting

SHARED_ROOT = Path("/shared")
FAST_SEARCH_MODE = 0
SEMANTIC_TOOL_THRESHOLD = 0.25
SUMMARY_PREVIEW_CHARS = 300
MAIL_BODY_CHARS = 6000
NO_TEXT = "[No readable text in this file]"
DEFAULT_FILE_LIMIT = 8
MAX_FILE_LIMIT = 25
DEFAULT_TASK_LIMIT = 30
DEFAULT_TIME_LIMIT = 50
DEFAULT_CONTACT_LIMIT = 20
DEFAULT_MAIL_LIMIT = 10
MAX_LIST_LIMIT = 100
ABOUT_ME_SETTING = "chat_user_description"

JsonRow = dict[str, object]


def bounded(value: int, upper: int) -> int:
    """
    Clamp a limit argument between 1 and an upper bound

    Args:
        value (int): asked limit
        upper (int): highest allowed
    Returns:
        int: clamped limit
    """
    return min(upper, max(1, value))


def shared_file(raw_path: str) -> Path:
    """
    Resolve a path given by the model to an existing library file

    Args:
        raw_path (str): absolute path, or path relative to the library root
    Returns:
        Path: resolved file inside the library
    Raises:
        ToolError: when the path leaves the library or is not a file
    """
    root = SHARED_ROOT.resolve()
    candidate = Path(raw_path)
    resolved = (candidate if candidate.is_absolute() else root / candidate).resolve()
    if root not in resolved.parents or not resolved.is_file():
        raise ToolError(f"No library file at '{raw_path}'. Use search_files to find paths.")
    return resolved


def file_entry(path: str) -> JsonRow:
    """
    Describe a file for a search result

    Args:
        path (str): file path
    Returns:
        JsonRow: path and summary preview
    """
    record = SummarizeManager.get(path)
    summary = record["summary"][:SUMMARY_PREVIEW_CHARS] if record else None
    return {"path": path, "summary": summary}


def semantic_matches(query: str, limit: int) -> list[str]:
    """
    Find files by meaning when retrieval is enabled

    Args:
        query (str): search text
        limit (int): maximum files
    Returns:
        list[str]: paths, best first (empty when retrieval is off)
    """
    if not load_config().rag_enabled:
        return []
    from controllers.EmbeddingManager import EmbeddingManager

    vector = EmbeddingManager.encode_query(query)
    return [path for path, _score in EmbeddingManager.search(vector, top_k=limit, min_similarity=SEMANTIC_TOOL_THRESHOLD)]


def search_files(args: ToolArgs) -> list[JsonRow]:
    """
    Search library files by name, summary, keywords, notes and meaning (no query: the newest files)

    Args:
        args (ToolArgs): query, limit
    Returns:
        list[JsonRow]: matching files with summary previews
    """
    query = args.text("query")
    limit = bounded(args.integer("limit", DEFAULT_FILE_LIMIT), MAX_FILE_LIMIT)
    if query is None:
        # Paths start with their day folder (/shared/YYYY-MM-DD/...): reverse order is newest first.
        newest = sorted(FileManager.search_files(), reverse=True)[:limit]
        return [file_entry(path) for path in newest]
    keyword_hits = FileManager.search_files(text=query, search_mode=FAST_SEARCH_MODE)
    merged = list(dict.fromkeys(semantic_matches(query, limit) + list(keyword_hits)))
    return [file_entry(path) for path in merged[:limit]]


def read_file(args: ToolArgs) -> str:
    """
    Read the text of one library file with its summary, notes, projects and tags

    Args:
        args (ToolArgs): path
    Returns:
        str: file content
    """
    path = str(shared_file(args.required_text("path")))
    content = read_content(path, include_note=True, include_projects=True, include_tags=True, include_summary=True)
    return paged_text(content or NO_TEXT, max(0, args.integer("start", 0)), f"File: {path}")


def project_rows(query: str | None = None) -> list[JsonRow]:
    """
    Projects whose name or description contains the query

    Args:
        query (str | None): text to look for, None for every project
    Returns:
        list[JsonRow]: name and description, by name
    """
    with get_db() as db:
        statement = db.query(Project)
        if query:
            pattern = f"%{query}%"
            statement = statement.filter(or_(Project.name.ilike(pattern), Project.description.ilike(pattern)))
        return [
            {"name": project.name, "description": project.description}
            for project in statement.order_by(Project.name).all()
        ]


def list_projects(args: ToolArgs) -> list[JsonRow]:
    """
    List every project with its description

    Args:
        args (ToolArgs): unused
    Returns:
        list[JsonRow]: projects
    """
    return project_rows()


def task_projects(task_ids: list[str]) -> dict[str, list[str]]:
    """
    Projects of several tasks

    Args:
        task_ids (list[str]): task ids
    Returns:
        dict[str, list[str]]: project names per task id
    """
    projects: dict[str, list[str]] = {}
    with get_db() as db:
        for link in db.query(TaskProject).filter(TaskProject.task_id.in_(task_ids)).all():
            projects.setdefault(str(link.task_id), []).append(str(link.project_name))
    return projects


def task_rows(
    project: str | None, include_completed: bool, limit: int, query: str | None = None
) -> list[JsonRow]:
    """
    Tasks, open ones first by due day (undated last)

    Args:
        project (str | None): only tasks of this project
        include_completed (bool): also list completed tasks
        limit (int): maximum tasks
        query (str | None): text in the title or description
    Returns:
        list[JsonRow]: tasks with their projects
    """
    with get_db() as db:
        statement = db.query(Task)
        if project:
            statement = statement.join(TaskProject, TaskProject.task_id == Task.id).filter(TaskProject.project_name == project)
        if not include_completed:
            statement = statement.filter(Task.completed.is_(None))
        if query:
            pattern = f"%{query}%"
            statement = statement.filter(or_(Task.title.ilike(pattern), Task.description.ilike(pattern)))
        rows = [
            {"id": task.id, "title": task.title, "due": task.end_date, "completed": task.completed, "priority": task.priority}
            for task in statement.all()
        ]
    rows.sort(key=lambda row: (row["completed"] is not None, row["due"] is None, str(row["due"] or "")))
    projects = task_projects([str(row["id"]) for row in rows[:limit]])
    return [{**row, "projects": projects.get(str(row["id"]), [])} for row in rows[:limit]]


def list_tasks(args: ToolArgs) -> list[JsonRow]:
    """
    List tasks, open ones by default, soonest due first

    Args:
        args (ToolArgs): project, include_completed, limit
    Returns:
        list[JsonRow]: tasks
    """
    limit = bounded(args.integer("limit", DEFAULT_TASK_LIMIT), MAX_LIST_LIMIT)
    return task_rows(args.text("project"), args.flag("include_completed"), limit)


def search_time_entries(args: ToolArgs) -> list[JsonRow]:
    """
    Search time entries by title text, day range and project

    Args:
        args (ToolArgs): query, start_date, end_date, project, limit
    Returns:
        list[JsonRow]: entries, newest first
    Raises:
        ToolError: when a date is malformed
    """
    limit = bounded(args.integer("limit", DEFAULT_TIME_LIMIT), MAX_LIST_LIMIT)
    try:
        records = search_calendar_records(
            query=args.text("query"),
            start_date=args.text("start_date"),
            end_date=args.text("end_date"),
            project=args.text("project"),
        )
    except HTTPException as error:
        raise ToolError(str(error.detail)) from error
    keys = ("date", "start_time", "time_spent", "title", "description", "projects", "tags")
    return [{key: record.get(key) for key in keys} for record in records[:limit]]


def contact_rows(query: str | None, limit: int) -> list[JsonRow]:
    """
    People whose name, email, company or role contains the query

    Args:
        query (str | None): text to look for, None for everyone
        limit (int): maximum contacts
    Returns:
        list[JsonRow]: contacts, by name
    """
    with get_db() as db:
        statement = db.query(Contact)
        if query:
            pattern = f"%{query}%"
            statement = statement.filter(
                or_(
                    Contact.name.ilike(pattern),
                    email_search(pattern),
                    Contact.company.ilike(pattern),
                    Contact.role.ilike(pattern),
                )
            )
        contacts = statement.order_by(Contact.name).limit(limit).all()
        emails = emails_by_contact(db, contacts)
        return [
            {"id": contact.id, "name": contact.name, "email": ", ".join(emails[contact.id]), "company": contact.company, "role": contact.role}
            for contact in contacts
        ]


def find_contacts(args: ToolArgs) -> list[JsonRow]:
    """
    Find people by name, email, company or role (no query: everyone, by name)

    Args:
        args (ToolArgs): query, limit
    Returns:
        list[JsonRow]: contacts
    """
    limit = bounded(args.integer("limit", DEFAULT_CONTACT_LIMIT), MAX_LIST_LIMIT)
    return contact_rows(args.text("query"), limit)


def mail_rows(query: str | None, limit: int, folder: str | None = None) -> list[JsonRow]:
    """
    Stored mail whose subject, sender or preview contains the query, newest first

    Args:
        query (str | None): text to look for, None for the latest mail
        limit (int): maximum messages
        folder (str | None): only mail of this server folder ("INBOX" for the inbox), None for all
    Returns:
        list[JsonRow]: messages
    """
    with get_db() as db:
        statement = db.query(MailMessage).filter(MailMessage.trashed_at.is_(None), MailMessage.is_purged.is_(False))
        if folder:
            statement = statement.filter(MailMessage.folder == folder)
        if query:
            pattern = f"%{query}%"
            columns = (MailMessage.subject, MailMessage.sender_email, MailMessage.sender_name, MailMessage.snippet)
            statement = statement.filter(or_(*(column.ilike(pattern) for column in columns)))
        messages = statement.order_by(MailMessage.date.desc()).limit(limit).all()
        return [
            {
                "id": message.id,
                "date": message.date,
                "from": f"{message.sender_name} <{message.sender_email}>",
                "subject": message.subject,
                "folder": message.folder,
                "summary": message.summary or message.snippet,
            }
            for message in messages
        ]


def search_mail(args: ToolArgs) -> list[JsonRow]:
    """
    Search stored mail by subject, sender and preview text, newest first (no query: the latest mail)

    Args:
        args (ToolArgs): query, limit, folder
    Returns:
        list[JsonRow]: messages
    """
    limit = bounded(args.integer("limit", DEFAULT_MAIL_LIMIT), MAX_LIST_LIMIT)
    return mail_rows(args.text("query"), limit, args.text("folder"))


def mail_detail(mail_id: str, start: int = 0) -> JsonRow:
    """
    Headers and one page of the text body of one stored mail

    Args:
        mail_id (str): mail id
        start (int): first body character
    Returns:
        JsonRow: headers, body page and, when the body goes on, where the next page starts
    Raises:
        ToolError: when the mail is unknown or trashed
    """
    with get_db() as db:
        message: MailMessage | None = db.get(MailMessage, mail_id)
        if message is None or message.trashed_at is not None:
            raise ToolError("No mail with this id. Use search_mail to find ids.")
        return {
            "date": message.date,
            "from": f"{message.sender_name} <{message.sender_email}>",
            "to": message.recipients,
            "cc": message.cc,
            "subject": message.subject,
            "body": message.body_text[start : start + MAIL_BODY_CHARS],
            **body_position(len(message.body_text), start),
        }


def body_position(total: int, start: int) -> JsonRow:
    """
    Where a mail body page sits, when the body does not fit one page

    Args:
        total (int): body length
        start (int): first character shown
    Returns:
        JsonRow: empty for a whole body, else the range and the next start
    Raises:
        ToolError: when start is past the end of the body
    """
    if start and start >= total:
        raise ToolError(f"start={start} is past the end of the body ({total} characters).")
    end = min(total, start + MAIL_BODY_CHARS)
    if start == 0 and end == total:
        return {}
    position: JsonRow = {"body_characters": f"{start}-{end} of {total}"}
    if end < total:
        position["next_start"] = end
    return position


def read_mail(args: ToolArgs) -> JsonRow:
    """
    Read one stored mail

    Args:
        args (ToolArgs): id
    Returns:
        JsonRow: headers and text body
    """
    return mail_detail(args.required_text("id"), max(0, args.integer("start", 0)))


def about_me(args: ToolArgs) -> str:
    """
    Read the user's "About me" text from the settings

    Args:
        args (ToolArgs): no arguments
    Returns:
        str: what the user wrote about themselves
    Raises:
        ToolError: when the user has not written it
    """
    text = get_setting(ABOUT_ME_SETTING, "")
    if not isinstance(text, str) or not text.strip():
        raise ToolError("The user has not written an About me (Settings → Assistant).")
    return text.strip()


READ_TOOLS = (
    Tool(
        "search_files",
        "Search the user's library (file names, summaries, keywords, notes, meaning). Returns paths with summaries.",
        search_files,
        (
            ToolParam("query", "string", "words to look for (empty: all files, newest first)"),
            ToolParam("limit", "integer", f"maximum files (default {DEFAULT_FILE_LIMIT})"),
        ),
        group="files",
    ),
    Tool(
        "read_file",
        "Read the text of one library file, with its summary, notes, projects and tags, page by page.",
        read_file,
        (ToolParam("path", "string", "file path from search_files", required=True), START_PARAM),
        group="files",
        taints=always_taints,
    ),
    Tool("list_projects", "List every project with its description.", list_projects, group="projects"),
    Tool(
        "list_tasks",
        "List tasks (open ones unless include_completed), soonest due first.",
        list_tasks,
        (
            ToolParam("project", "string", "only tasks of this project"),
            ToolParam("include_completed", "boolean", "also list completed tasks"),
            ToolParam("limit", "integer", f"maximum tasks (default {DEFAULT_TASK_LIMIT})"),
        ),
        group="projects",
    ),
    Tool(
        "search_time_entries",
        "Search logged time entries (hours worked) by title, day range and project.",
        search_time_entries,
        (
            ToolParam("query", "string", "text in the entry title"),
            ToolParam("start_date", "string", "first day, YYYY-MM-DD"),
            ToolParam("end_date", "string", "last day included, YYYY-MM-DD"),
            ToolParam("project", "string", "project name"),
            ToolParam("limit", "integer", f"maximum entries (default {DEFAULT_TIME_LIMIT})"),
        ),
        group="time",
    ),
    Tool(
        "find_contacts",
        "Find people by name, email, company or role.",
        find_contacts,
        (
            ToolParam("query", "string", "text to look for (empty: everyone, by name)"),
            ToolParam("limit", "integer", f"maximum people (default {DEFAULT_CONTACT_LIMIT})"),
        ),
        group="people",
    ),
    Tool(
        "search_mail",
        "Search stored mail by subject, sender or preview text, newest first, optionally in one folder.",
        search_mail,
        (
            ToolParam("query", "string", "text to look for (empty: the latest mail)"),
            ToolParam("limit", "integer", f"maximum messages (default {DEFAULT_MAIL_LIMIT})"),
            ToolParam("folder", "string", 'only this folder, from mail_folders ("INBOX" for the inbox)'),
        ),
        group="people",
        taints=always_taints,
    ),
    Tool(
        "read_mail",
        "Read one stored mail with its body (long bodies page by page: pass next_start as start).",
        read_mail,
        (ToolParam("id", "string", "mail id from search_mail", required=True), START_PARAM),
        group="people",
        taints=always_taints,
    ),
    Tool(
        "about_me",
        "Read what the user wrote about themselves (role, work, projects, preferences, writing style). "
        "Call it when personal context would change the answer.",
        about_me,
        group="profile",
    ),
)
