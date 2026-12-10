"""Library audio and video carrying the linked tag, listed as meetings (like the Research tag)."""

import logging
import os
import re
from datetime import datetime
from pathlib import Path
from typing import List, Set

from controllers.meetings import store
from db import Meeting, TagFile, get_db
from utils import guess_mime

logger = logging.getLogger(__name__)

MEDIA_PREFIXES = ("audio/", "video/")
# Library paths look like /shared/<YYYY-MM-DD>/<folder>/<name>.
DATE_FOLDER = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def tagged_media(tag: str) -> List[str]:
    """
    List the existing audio and video files carrying a tag

    Args:
        tag (str): linked tag, empty for none
    Returns:
        List[str]: library paths
    """
    if not tag:
        return []
    with get_db() as db:
        files = [row.file for row in db.query(TagFile).filter(TagFile.tag == tag)]
    return sorted(
        file
        for file in set(files)
        if guess_mime(file).startswith(MEDIA_PREFIXES) and os.path.isfile(file)
    )


def library_date(path: str) -> datetime:
    """
    Date a library file: its date folder, else its modification time

    Args:
        path (str): library path
    Returns:
        datetime: date
    """
    for part in Path(path).parts:
        if DATE_FOLDER.match(part):
            try:
                return datetime.fromisoformat(part)
            except ValueError:
                break
    return datetime.fromtimestamp(os.path.getmtime(path))


def known_files() -> Set[str]:
    """
    List the library files already shown by a meeting: linked files and saved copies

    Returns:
        Set[str]: library paths
    """
    with get_db() as db:
        rows = db.query(Meeting.library_file, Meeting.saved_files).all()
    linked = {row.library_file for row in rows if row.library_file}
    saved = {path for row in rows for path in store.load_paths(row.saved_files)}
    return linked | saved


def sync_tagged(files: List[str]) -> int:
    """
    Create a meeting for each tagged file that has none (not transcribed yet)

    Args:
        files (List[str]): tagged audio and video files
    Returns:
        int: meetings created
    """
    known = known_files()
    new_files = [file for file in files if file not in known]
    if not new_files:
        return 0
    with get_db() as db:
        for file in new_files:
            path = Path(file)
            db.add(
                Meeting(
                    title=path.stem[: store.MAX_TITLE_LENGTH],
                    created=library_date(file),
                    source=store.SOURCE_LIBRARY,
                    status=store.STATUS_NEW,
                    audio_name=path.name[: store.MAX_TITLE_LENGTH],
                    original_name=path.name[: store.MAX_TITLE_LENGTH],
                    library_file=file,
                )
            )
        db.commit()
    logger.info("Meetings >> %d tagged file(s) added", len(new_files))
    return len(new_files)
