import io
import json
from datetime import datetime
from pathlib import Path

import pytest
from conftest import SessionFactory

from controllers.contact_links import contact_links
from controllers.meetings import store
from db.models import (
    CalendarContact,
    CalendarProject,
    CalendarRecord,
    Contact,
    Meeting,
    Project,
    Task,
    TaskContact,
)


def seed(session_factory: SessionFactory) -> str:
    """
    Create a person with tasks, time entries and a meeting

    Args:
        session_factory (SessionFactory): test database
    Returns:
        str: contact id
    """
    with session_factory() as db:
        ada = Contact(id="ada", name="Ada", notes="")
        db.add_all([ada, Contact(id="bob", name="Bob", notes=""), Project(name="Apollo", color="#000")])
        db.add_all([
            Task(id="t-done", title="Done", completed=datetime(2026, 1, 2), priority=1.0),
            Task(id="t-late", title="Later", end_date=datetime(2026, 3, 1), priority=0.0),
            Task(id="t-soon", title="Soon", end_date=datetime(2026, 2, 1), priority=0.0),
            Task(id="t-other", title="Not hers", priority=0.0),
        ])
        db.add_all([TaskContact(task_id=task, contact_id="ada") for task in ("t-done", "t-late", "t-soon")])
        db.add(TaskContact(task_id="t-other", contact_id="bob"))
        db.add_all([
            CalendarRecord(id="r1", title="Call", date=datetime(2026, 1, 5), start_time=datetime(2026, 1, 5, 9, 30), time_spent=1.5),
            CalendarRecord(id="r2", title="Review", date=datetime(2026, 2, 5), time_spent=0.5),
        ])
        db.add_all([CalendarContact(calendar_id="r1", contact_id="ada"), CalendarContact(calendar_id="r2", contact_id="ada")])
        db.add(CalendarProject(calendar_id="r1", project="Apollo"))
        db.commit()
    return "ada"


def test_tasks_records_and_meetings_of_a_person(
    session_factory: SessionFactory, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    contact_id = seed(session_factory)
    monkeypatch.setattr(store, "MEETINGS_ROOT", tmp_path)
    linked = store.create_upload("call.mp3", io.BytesIO(b"x"))
    other = store.create_upload("other.mp3", io.BytesIO(b"x"))
    with session_factory() as db:
        meeting = db.get(Meeting, linked)
        assert meeting is not None
        meeting.speaker_contacts = json.dumps({"SPEAKER_01": "ada", "SPEAKER_00": "bob"})
        other_meeting = db.get(Meeting, other)
        assert other_meeting is not None
        other_meeting.speaker_contacts = json.dumps({"SPEAKER_00": "adam"})
        db.commit()
    with session_factory() as db:
        links = contact_links(db, contact_id)
    assert [task.id for task in links.tasks] == ["t-soon", "t-late", "t-done"]
    assert [(record.id, record.start_time, record.projects) for record in links.records] == [
        ("r2", None, []),
        ("r1", "09:30", ["Apollo"]),
    ]
    assert [(item.id, item.speakers) for item in links.meetings] == [(linked, ["SPEAKER_01"])]
