"""Optional parts of the morning digest: Kanban boards and tracked activity."""

from dataclasses import dataclass
from datetime import datetime, time, timedelta

from sqlalchemy import ColumnElement, func

from controllers.notifications.digest_sources import ONE_DAY, DayWindow
from controllers.notifications.digest_text import (
    BULLET,
    INDENT,
    MAX_LISTED,
    more_line,
    shorten,
)
from db import Task, get_db
from db.models import (
    CalendarProject,
    CalendarRecord,
    KanbanBoard,
    KanbanColumn,
    KanbanColumnTask,
    TaskHistory,
)

MOVED_KIND = "moved"
ACTIVITY_SPAN_DAYS = 7
MAX_PROJECTS = 3
HOURS_DECIMALS = 1
MAX_TITLE_CHARS = 80
# Card titles listed per column (most important first), and their length.
CARDS_PER_COLUMN = 4
MAX_CARD_CHARS = 40


@dataclass(frozen=True)
class ColumnCount:
    """Open cards of one board column, with the titles of the most important ones."""

    name: str
    open_cards: int
    top_titles: tuple[str, ...] = ()


@dataclass(frozen=True)
class BoardLine:
    """One board and its columns, in board order."""

    name: str
    columns: tuple[ColumnCount, ...]


@dataclass(frozen=True)
class BoardBrief:
    """Boards with their open cards, and yesterday's moves and new cards."""

    boards: tuple[BoardLine, ...] = ()
    moved_yesterday: int = 0
    created_yesterday: int = 0


@dataclass(frozen=True)
class ProjectTime:
    """Hours tracked on one project."""

    project: str
    hours: float


@dataclass(frozen=True)
class EntryLine:
    """One time entry of yesterday."""

    title: str
    hours: float


@dataclass(frozen=True)
class ActivityBrief:
    """Time tracked yesterday and over the last days."""

    hours: float = 0.0
    entries: tuple[EntryLine, ...] = ()
    projects: tuple[ProjectTime, ...] = ()
    span_hours: float = 0.0


def hours_text(hours: float) -> str:
    """
    Format hours with one decimal at most

    Args:
        hours (float): hours
    Returns:
        str: "2.5 h", "3 h"
    """
    return f"{round(hours, HOURS_DECIMALS):g} h"


def _open_cards_per_column() -> dict[str, list[str]]:
    """
    List open (not completed) card titles per column, most important first

    Args:
        None
    Returns:
        dict[str, list[str]]: column id → titles (priority, then due date, then title)
    """
    with get_db() as db:
        rows = (
            db.query(KanbanColumnTask.column_id, Task.title)
            .join(Task, Task.id == KanbanColumnTask.task_id)
            .filter(Task.completed.is_(None))
            .order_by(
                Task.priority.desc(),
                Task.end_date.is_(None),
                Task.end_date,
                Task.title,
            )
            .all()
        )
    cards: dict[str, list[str]] = {}
    for column_id, title in rows:
        cards.setdefault(str(column_id), []).append(str(title))
    return cards


def _column_count(name: str, titles: list[str]) -> ColumnCount:
    """
    Column with its open card count and first titles

    Args:
        name (str): column name
        titles (list[str]): open card titles, most important first
    Returns:
        ColumnCount: column
    """
    return ColumnCount(name, len(titles), tuple(titles[:CARDS_PER_COLUMN]))


def collect_boards(window: DayWindow) -> BoardBrief:
    """
    Gather every board with its open cards per column, and yesterday's card activity

    Args:
        window (DayWindow): local day
    Returns:
        BoardBrief: boards
    """
    cards = _open_cards_per_column()
    yesterday = window.start - ONE_DAY
    with get_db() as db:
        boards = db.query(KanbanBoard).order_by(KanbanBoard.name).all()
        columns = db.query(KanbanColumn).order_by(KanbanColumn.position).all()
        moved = (
            db.query(TaskHistory)
            .filter(TaskHistory.kind == MOVED_KIND)
            .filter(TaskHistory.occurred_at >= yesterday)
            .filter(TaskHistory.occurred_at < window.start)
            .count()
        )
        created = (
            db.query(Task)
            .filter(Task.created_at >= yesterday, Task.created_at < window.start)
            .count()
        )
        lines = tuple(
            BoardLine(
                str(board.name),
                tuple(
                    _column_count(str(column.name), cards.get(str(column.id), []))
                    for column in columns
                    if column.board_id == board.id
                ),
            )
            for board in boards
        )
    return BoardBrief(lines, moved, created)


def _column_item(column: ColumnCount) -> str:
    """
    Format one column with its first card titles

    Args:
        column (ColumnCount): column with open cards
    Returns:
        str: indented line
    """
    titles = ", ".join(shorten(title, MAX_CARD_CHARS) for title in column.top_titles)
    hidden = column.open_cards - len(column.top_titles)
    extra = f" +{hidden}" if hidden > 0 else ""
    return f"{INDENT}{INDENT}{column.name} ({column.open_cards}): {titles}{extra}"


def _board_lines(board: BoardLine) -> list[str]:
    """
    Format one board: its name, then each non-empty column with its first cards

    Args:
        board (BoardLine): board
    Returns:
        list[str]: lines
    """
    name = shorten(board.name, MAX_TITLE_CHARS)
    filled = [column for column in board.columns if column.open_cards]
    if not filled:
        return [f"{BULLET}{name}: no open card"]
    return [f"{BULLET}{name}"] + [_column_item(column) for column in filled]


def boards_section(brief: BoardBrief) -> str:
    """
    Boards part of the digest (empty without boards)

    Args:
        brief (BoardBrief): boards
    Returns:
        str: section text
    """
    if not brief.boards:
        return ""
    head = (
        f"🗂 Boards — {brief.moved_yesterday} card move(s), "
        f"{brief.created_yesterday} new card(s) yesterday"
    )
    lines = [head]
    for board in brief.boards[:MAX_LISTED]:
        lines += _board_lines(board)
    lines += more_line(len(brief.boards), MAX_LISTED, "board(s)")
    return "\n".join(lines)


def _project_hours(first_day: datetime, end: datetime) -> tuple[ProjectTime, ...]:
    """
    Hours per project between two local days, most tracked first

    Args:
        first_day (datetime): first local day (midnight)
        end (datetime): day after the last one (midnight)
    Returns:
        tuple[ProjectTime, ...]: up to MAX_PROJECTS projects
    """
    total: ColumnElement[float] = func.sum(CalendarRecord.time_spent)
    with get_db() as db:
        rows = (
            db.query(CalendarProject.project, total)
            .join(CalendarRecord, CalendarRecord.id == CalendarProject.calendar_id)
            .filter(CalendarRecord.date >= first_day, CalendarRecord.date < end)
            .group_by(CalendarProject.project)
            .order_by(total.desc())
            .limit(MAX_PROJECTS)
            .all()
        )
    return tuple(ProjectTime(str(name), float(hours or 0)) for name, hours in rows)


def collect_activity(window: DayWindow) -> ActivityBrief:
    """
    Gather the time entries of yesterday (local days) and the last week's total

    Args:
        window (DayWindow): local day
    Returns:
        ActivityBrief: activity
    """
    today = datetime.combine(window.day, time())
    yesterday = today - ONE_DAY
    span_start = today - timedelta(days=ACTIVITY_SPAN_DAYS)
    with get_db() as db:
        records = (
            db.query(CalendarRecord)
            .filter(CalendarRecord.date >= yesterday, CalendarRecord.date < today)
            .order_by(CalendarRecord.time_spent.desc())
            .all()
        )
        span = (
            db.query(func.sum(CalendarRecord.time_spent))
            .filter(CalendarRecord.date >= span_start, CalendarRecord.date < today)
            .scalar()
        )
        entries = tuple(
            EntryLine(str(row.title), float(row.time_spent)) for row in records
        )
    return ActivityBrief(
        hours=sum(entry.hours for entry in entries),
        entries=entries,
        projects=_project_hours(yesterday, today),
        span_hours=float(span or 0),
    )


def activity_section(brief: ActivityBrief) -> str:
    """
    Activity part of the digest

    Args:
        brief (ActivityBrief): activity
    Returns:
        str: section text
    """
    week = f"last {ACTIVITY_SPAN_DAYS} days {hours_text(brief.span_hours)}"
    if not brief.entries:
        return f"⏱ Time tracked — nothing tracked yesterday · {week}"
    head = (
        f"⏱ Time tracked — yesterday {hours_text(brief.hours)} over "
        f"{len(brief.entries)} entr(y/ies) · {week}"
    )
    lines = [head]
    if brief.projects:
        spent = " · ".join(f"{p.project} {hours_text(p.hours)}" for p in brief.projects)
        lines.append(f"{INDENT}Projects: {spent}")
    lines += [
        f"{BULLET}{shorten(entry.title, MAX_TITLE_CHARS)} ({hours_text(entry.hours)})"
        for entry in brief.entries[:MAX_LISTED]
    ]
    lines += more_line(len(brief.entries), MAX_LISTED, "entr(y/ies)")
    return "\n".join(lines)
