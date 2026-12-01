"""Timeline of a project or person."""

from dataclasses import asdict

from fastapi import APIRouter, HTTPException

from controllers.timeline import Owner, build_timeline
from db import get_db
from db.models import Contact, Project

HTTP_NOT_FOUND = 404

router = APIRouter(prefix="/timeline", tags=["Timeline"])


def timeline_of(owner: Owner, key: str) -> list[dict[str, object]]:
    """
    Build a timeline after checking its owner exists

    Args:
        owner (Owner): "project" or "contact"
        key (str): project name or contact id
    Returns:
        list[dict[str, object]]: events, newest first
    Raises:
        HTTPException: 404 when the project or contact does not exist
    """
    model = Project if owner == "project" else Contact
    with get_db() as db:
        if db.get(model, key) is None:
            raise HTTPException(HTTP_NOT_FOUND, f"{owner.capitalize()} not found.")
        return [asdict(event) for event in build_timeline(db, owner, key)]


@router.get("/project/{name}")
def project_timeline(name: str) -> list[dict[str, object]]:
    """
    Files, tasks and time entries of a project, newest first

    Args:
        name (str): project name
    Returns:
        list[dict[str, object]]: events (kind, date, title, detail, ref)
    """
    return timeline_of("project", name)


@router.get("/contact/{contact_id}")
def contact_timeline(contact_id: str) -> list[dict[str, object]]:
    """
    Files, tasks, time entries and mail of a person, newest first

    Args:
        contact_id (str): contact id
    Returns:
        list[dict[str, object]]: events (kind, date, title, detail, ref)
    """
    return timeline_of("contact", contact_id)
