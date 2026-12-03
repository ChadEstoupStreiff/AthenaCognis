"""System health events: new version on GitHub, disk almost full."""

import shutil
from collections.abc import Callable
from pathlib import Path

from controllers.notifications import events as ev
from controllers.update_check import UpdateStatus

FILES_ROOT = Path("/shared")
BYTES_PER_GB = 1024**3
PERCENT = 100
BEHIND_STATE = "behind"

Emitter = Callable[[str, dict[str, object]], None]
StatusReader = Callable[[], UpdateStatus]
UsageReader = Callable[[Path], tuple[int, int, int]]


class UpdateWatch:
    """Announces each new GitHub commit count once."""

    def __init__(self) -> None:
        """
        Start with nothing announced
        """
        self.announced: tuple[str, int] | None = None

    def check(self, read_status: StatusReader, send: Emitter) -> bool:
        """
        Emit `update.available` when the install falls further behind GitHub

        Args:
            read_status (StatusReader): update status reader
            send (Emitter): event emitter
        Returns:
            bool: True when emitted
        """
        status = read_status()
        if status.state != BEHIND_STATE:
            self.announced = None
            return False
        current = (status.local_commit, status.behind_by)
        if current == self.announced:
            return False
        self.announced = current
        send(
            ev.UPDATE_AVAILABLE,
            {"behind_by": status.behind_by, "branch": status.local_branch},
        )
        return True


class DiskWatch:
    """Announces once when the disk passes the threshold, again after it went back under."""

    def __init__(self) -> None:
        """
        Start below the threshold
        """
        self.is_alerted = False

    def check(
        self,
        threshold_percent: int,
        send: Emitter,
        usage: UsageReader = shutil.disk_usage,
        root: Path = FILES_ROOT,
    ) -> bool:
        """
        Emit `system.disk_low` when the used share crosses the threshold

        Args:
            threshold_percent (int): alert level, percent used
            send (Emitter): event emitter
            usage (UsageReader): disk usage reader (total, used, free bytes)
            root (Path): mount of the user's files
        Returns:
            bool: True when emitted
        Raises:
            OSError: when the mount cannot be read
        """
        total, used, free = usage(root)
        used_percent = round(used * PERCENT / total) if total else 0
        if used_percent < threshold_percent:
            self.is_alerted = False
            return False
        if self.is_alerted:
            return False
        self.is_alerted = True
        send(
            ev.DISK_LOW,
            {"used_percent": used_percent, "free_gb": round(free / BYTES_PER_GB, 1)},
        )
        return True
