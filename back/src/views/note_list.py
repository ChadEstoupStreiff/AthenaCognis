"""Post-it list route: pinned notes left out, newest first, paged."""

from fastapi import APIRouter, HTTPException, Query

from controllers.note_list import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE, list_notes
from db import PinnedFile, get_db

HTTP_BAD_REQUEST = 400

router = APIRouter(prefix="/note-list", tags=["Notes"])


def pinned_paths() -> frozenset[str]:
    """
    Paths of every pinned file

    Returns:
        frozenset[str]: pinned paths
    """
    db = get_db()
    try:
        return frozenset(row.file for row in db.query(PinnedFile).all())
    finally:
        db.close()


@router.get("")
def get_note_page(
    query: str = "",
    offset: int = Query(0, ge=0),
    limit: int = Query(DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
) -> dict[str, object]:
    """
    Page of unpinned Markdown files (every folder) matching a search, newest first

    Args:
        query (str): search words matched against day and name
        offset (int): matching notes to skip
        limit (int): page size
    Returns:
        dict[str, object]: {"paths", "has_more"}
    Raises:
        HTTPException: 400 invalid paging
    """
    try:
        page = list_notes(query, offset, limit, pinned_paths())
    except ValueError as error:
        raise HTTPException(status_code=HTTP_BAD_REQUEST, detail=str(error)) from error
    return page.to_json()
