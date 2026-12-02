"""Board history stamps: task edits and column moves."""

import asyncio
from collections.abc import Callable, Iterator
from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import views.tasks
from db import KanbanBoard, KanbanColumn, KanbanColumnTask, Project, Task, TaskHistory
from db.models import Base

NOW = datetime(2026, 11, 18, 14, 30)
SessionFactory = Callable[[], Session]


@pytest.fixture
def factory(monkeypatch: pytest.MonkeyPatch) -> Iterator[SessionFactory]:
    """
    Point the task views to an in-memory board with one task in column c1

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        Iterator[SessionFactory]: session factory
    """
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    session_factory: SessionFactory = sessionmaker(bind=engine)
    monkeypatch.setattr(views.tasks, "get_db", session_factory)
    monkeypatch.setattr(views.tasks, "utc_now", lambda: NOW)
    with session_factory() as session:
        session.add_all(
            [
                KanbanBoard(id="b1", name="Sprint"),
                KanbanColumn(id="c1", board_id="b1", name="Todo", color="#000", position=0),
                KanbanColumn(id="c2", board_id="b1", name="Done", color="#000", position=1),
                Project(name="Alpha", color="#000"),
                Task(id="t1", title="Task", priority=0),
                KanbanColumnTask(column_id="c1", task_id="t1"),
            ]
        )
        session.commit()
    yield session_factory
    engine.dispose()


def history_of(factory: SessionFactory) -> list[tuple[str, str]]:
    """
    List the recorded history of task t1, oldest first

    Args:
        factory (SessionFactory): database
    Returns:
        list[tuple[str, str]]: (kind, detail) pairs
    """
    with factory() as session:
        rows = session.query(TaskHistory).filter(TaskHistory.task_id == "t1").all()
        assert all(row.occurred_at == NOW for row in rows)
        return sorted((str(row.kind), str(row.detail)) for row in rows)


def test_new_task_stamps_creation(factory: SessionFactory) -> None:
    with factory() as session:
        task = session.get(Task, "t1")
        assert task is not None
        assert task.created_at is not None


def test_every_edit_is_recorded_with_changed_fields(factory: SessionFactory) -> None:
    rename = views.tasks.TaskCreateRequest(title="Renamed", priority=0)
    asyncio.run(views.tasks.update_task("t1", rename))
    asyncio.run(views.tasks.update_task("t1", rename))
    tagged = views.tasks.TaskCreateRequest(title="Renamed", priority=0, projects=["Alpha"])
    asyncio.run(views.tasks.update_task("t1", tagged))
    assert history_of(factory) == [("modified", "projects"), ("modified", "title")]


def test_edit_ignores_zone_and_microseconds(factory: SessionFactory) -> None:
    with factory() as session:
        session.query(Task).filter(Task.id == "t1").update({Task.end_date: NOW})
        session.commit()
    same = views.tasks.TaskCreateRequest(
        title="Task", priority=0, end_date=NOW.replace(microsecond=5, tzinfo=UTC)
    )
    asyncio.run(views.tasks.update_task("t1", same))
    assert history_of(factory) == []


def test_every_column_change_is_recorded(factory: SessionFactory) -> None:
    asyncio.run(views.tasks.move_task_to("c1", "t1"))
    asyncio.run(views.tasks.move_task_to("c2", "t1"))
    asyncio.run(views.tasks.move_task_to("c1", "t1"))
    assert history_of(factory) == [("moved", "Done → Todo"), ("moved", "Todo → Done")]
