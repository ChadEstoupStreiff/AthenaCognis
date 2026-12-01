"""Project and person timelines."""

from datetime import datetime

import pytest
from conftest import SessionFactory
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

import views.timeline
from controllers.timeline import build_timeline, file_date
from db.models import (
    CalendarContact,
    CalendarProject,
    CalendarRecord,
    Contact,
    ContactFile,
    MailAccount,
    MailMessage,
    Project,
    ProjectFile,
    Task,
    TaskProject,
)

PROJECT = "Alpha"
FILE = "/shared/2026-01-05/uploads/plan.pdf"


@pytest.fixture
def client(session_factory: SessionFactory, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    """
    Timeline API on a database holding a project and a contact with linked items

    Args:
        session_factory (SessionFactory): test database
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        TestClient: client
    """
    monkeypatch.setattr(views.timeline, "get_db", session_factory)
    with session_factory() as db:
        db.add(Project(name=PROJECT, color="#000"))
        contact = Contact(id="c1", name="Ada", email="ada@example.org")
        task = Task(id="t1", title="Draft", end_date=datetime(2026, 2, 1), completed=datetime(2026, 1, 20))
        record = CalendarRecord(
            id="r1", date=datetime(2026, 1, 10), start_time=datetime(1900, 1, 1, 9), time_spent=2.0, title="Meeting"
        )
        db.add_all([contact, task, record])
        db.flush()
        db.add_all(
            [
                ProjectFile(project=PROJECT, file=FILE),
                TaskProject(task_id="t1", project_name=PROJECT),
                CalendarProject(calendar_id="r1", project=PROJECT),
                CalendarContact(calendar_id="r1", contact_id="c1"),
                ContactFile(contact_id="c1", file=FILE),
            ]
        )
        add_mail(db)
        db.commit()
    app = FastAPI()
    app.include_router(views.timeline.router)
    return TestClient(app)


def add_mail(db: Session) -> None:
    """
    Store one mail from the contact

    Args:
        db (Session): session
    Returns:
        None
    """
    db.add(
        MailAccount(
            id="a1", label="Work", email="me@example.org", username="me", password="x",
            imap_host="imap", imap_port=993, smtp_host="smtp", smtp_port=465,
        )
    )
    db.flush()
    db.add(
        MailMessage(
            account_id="a1", folder="INBOX", uid=1, sender_email="ada@example.org", date=datetime(2026, 3, 1),
            subject="Hello",
        )
    )


def test_file_date_comes_from_the_day_folder() -> None:
    """
    Date a library file by its day folder
    """
    assert file_date(FILE) == datetime(2026, 1, 5)


def test_project_timeline_is_newest_first(client: TestClient) -> None:
    """
    List the project's due task, done task, time entry and file, newest first
    """
    events = client.get(f"/timeline/project/{PROJECT}").json()
    assert [event["kind"] for event in events] == ["task_due", "task_done", "time", "file"]
    assert events[2]["date"].startswith("2026-01-10T09:00") and events[2]["detail"] == "2 h"


def test_contact_timeline_includes_mail(client: TestClient) -> None:
    """
    Add mail from the person to their timeline
    """
    kinds = [event["kind"] for event in client.get("/timeline/contact/c1").json()]
    assert kinds == ["mail", "time", "file"]


def test_unknown_owner_is_404(client: TestClient) -> None:
    """
    Refuse unknown projects and contacts
    """
    assert client.get("/timeline/project/Nope").status_code == 404
    assert client.get("/timeline/contact/nope").status_code == 404


def test_timeline_limit(session_factory: SessionFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Cap the number of events
    """
    monkeypatch.setattr("controllers.timeline.MAX_EVENTS", 1)
    with session_factory() as db:
        db.add(Project(name="P", color="#000"))
        db.add_all([ProjectFile(project="P", file=f"/shared/2026-01-0{day}/f.txt") for day in (1, 2)])
        db.commit()
        assert len(build_timeline(db, "project", "P")) == 1
