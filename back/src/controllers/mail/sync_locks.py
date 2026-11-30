"""One lock per mail account: syncs and folder routing of an account never overlap."""

import threading

_LOCKS: dict[str, threading.Lock] = {}
_GUARD = threading.Lock()


def account_lock(account_id: str) -> threading.Lock:
    """
    Get the lock of an account

    Args:
        account_id (str): account id
    Returns:
        threading.Lock: lock shared by every sync and routing run of that account
    """
    with _GUARD:
        return _LOCKS.setdefault(account_id, threading.Lock())
