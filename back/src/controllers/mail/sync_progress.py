"""Current step of each running account sync, polled by the front while it fetches mail."""

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

STEP_CONNECTING = "Connecting"
STEP_INBOX = "Fetching inbox"
STEP_SENT = "Fetching sent mail"
STEP_FOLDER_LIST = "Listing folders"
STEP_FOLDERS = "Fetching folders"
STEP_TRASH = "Cleaning trash"

_STEPS: dict[str, str] = {}
_GUARD = threading.Lock()


@dataclass(frozen=True)
class SyncStep:
    """Step a running account sync is at."""

    account_id: str
    step: str


def set_step(account_id: str, step: str) -> None:
    """
    Record the step an account sync is at

    Args:
        account_id (str): account id
        step (str): human-readable step
    """
    with _GUARD:
        _STEPS[account_id] = step


@contextmanager
def tracking(account_id: str) -> Iterator[None]:
    """
    Track an account sync: starts at connecting, cleared when the sync ends

    Args:
        account_id (str): account id
    Returns:
        Iterator[None]: context of the sync
    """
    set_step(account_id, STEP_CONNECTING)
    try:
        yield
    finally:
        with _GUARD:
            _STEPS.pop(account_id, None)


def current() -> list[SyncStep]:
    """
    List the steps of the running syncs

    Returns:
        list[SyncStep]: one entry per account being synced
    """
    with _GUARD:
        return [SyncStep(account_id, step) for account_id, step in _STEPS.items()]
