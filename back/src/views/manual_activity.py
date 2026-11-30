"""Manual activity routes: read and write what the user did on a day."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from controllers.activity.base import JsonDict
from controllers.activity.manual_entries import (
    InvalidEntryError,
    delete_entry,
    get_entry,
    save_entry,
)

HTTP_BAD_REQUEST = 400

router = APIRouter(prefix="/activity/manual", tags=["Activity"])


class ManualEntryBody(BaseModel):
    """Markdown of a day and its moment in the feed."""

    content: str
    # Local noon of the day, so the entry falls inside that day's window.
    occurred_at: datetime


@contextmanager
def http_errors() -> Iterator[None]:
    """
    Map entry errors to HTTP errors

    Returns:
        Iterator[None]: guarded block
    Raises:
        HTTPException: 400 bad day or content
    """
    try:
        yield
    except InvalidEntryError as error:
        raise HTTPException(status_code=HTTP_BAD_REQUEST, detail=str(error)) from error


@router.get("/{day}")
def read_entry(day: str) -> JsonDict | None:
    """
    Return the entry of a day

    Args:
        day (str): local day "YYYY-MM-DD"
    Returns:
        JsonDict | None: entry, null when nothing written
    Raises:
        HTTPException: 400 malformed day
    """
    with http_errors():
        entry = get_entry(day)
    return entry.view() if entry is not None else None


@router.put("/{day}")
def write_entry(day: str, body: ManualEntryBody) -> JsonDict | None:
    """
    Store the entry of a day; blank content deletes it

    Args:
        day (str): local day "YYYY-MM-DD"
        body (ManualEntryBody): Markdown and moment
    Returns:
        JsonDict | None: stored entry, null when deleted
    Raises:
        HTTPException: 400 malformed day or content too long
    """
    with http_errors():
        entry = save_entry(day, body.content, body.occurred_at)
    return entry.view() if entry is not None else None


@router.delete("/{day}")
def remove_entry(day: str) -> None:
    """
    Delete the entry of a day

    Args:
        day (str): local day "YYYY-MM-DD"
    Returns:
        None
    Raises:
        HTTPException: 400 malformed day
    """
    with http_errors():
        delete_entry(day)
