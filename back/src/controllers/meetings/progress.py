"""Progress of a final pass shared through a small JSON file: stage, fraction done, time left."""

import json
import logging
import os
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence

logger = logging.getLogger(__name__)

PROGRESS_ENV = "MEETING_PROGRESS_FILE"
PROGRESS_FILE_NAME = "progress.json"
# Seconds between two writes (the page polls every 2 s).
WRITE_INTERVAL_SECONDS = 1.0
# No estimate before this share is done (too noisy).
MIN_FRACTION_FOR_ESTIMATE = 0.02

Clock = Callable[[], float]


@dataclass(frozen=True)
class Progress:
    """Where a final pass stands."""

    stage: str
    # 0–1, None while the stage has no measurable size (model loading).
    fraction: Optional[float]
    # Seconds left in this stage, None until it can be estimated.
    eta_seconds: Optional[float]
    # Position of the stage in the plan (from 1) and number of stages; None when unplanned.
    step: Optional[int] = None
    steps: Optional[int] = None
    # Every stage label in order, None when unplanned.
    plan: Optional[List[str]] = None


def estimate(done: float, total: float, elapsed: float) -> Optional[float]:
    """
    Estimate the time left from the pace so far

    Args:
        done (float): units done
        total (float): units in the stage
        elapsed (float): seconds spent in the stage
    Returns:
        Optional[float]: seconds left, None when too early to tell
    """
    if total <= 0 or done / total < MIN_FRACTION_FOR_ESTIMATE or elapsed <= 0:
        return None
    return elapsed * (total - done) / done


class ProgressFile:
    """Writes the progress of the running pass; a None path makes it a no-op."""

    def __init__(
        self, path: Optional[Path], clock: Clock = time.monotonic, plan: Sequence[str] = ()
    ) -> None:
        """
        Create the writer

        Args:
            path (Optional[Path]): progress file, None to write nothing
            clock (Clock): monotonic clock
            plan (Sequence[str]): stages in order, numbers them "step X of Y"
        """
        self.path = path
        self.plan = list(plan)
        self.clock = clock
        self.stage = ""
        self.stage_started = clock()
        self.last_write = float("-inf")

    @classmethod
    def from_environment(cls, plan: Sequence[str]) -> "ProgressFile":
        """
        Create the writer of the file named by MEETING_PROGRESS_FILE

        Args:
            plan (Sequence[str]): stages in order
        Returns:
            ProgressFile: writer, no-op when the variable is unset
        """
        value = os.environ.get(PROGRESS_ENV, "")
        return cls(Path(value) if value else None, plan=plan)

    def numbered(self, stage: str, fraction: Optional[float], eta: Optional[float]) -> Progress:
        """
        Build a progress with the stage number from the plan

        Args:
            stage (str): stage label
            fraction (Optional[float]): share done
            eta (Optional[float]): seconds left
        Returns:
            Progress: progress
        """
        if stage not in self.plan:
            return Progress(stage, fraction, eta)
        return Progress(
            stage, fraction, eta, self.plan.index(stage) + 1, len(self.plan), list(self.plan)
        )

    def start(self, stage: str) -> None:
        """
        Enter a stage without a measurable size (written at once)

        Args:
            stage (str): stage label
        Returns:
            None
        """
        self.stage, self.stage_started = stage, self.clock()
        self.write(self.numbered(stage, None, None))

    def report(self, stage: str, done: float, total: float) -> None:
        """
        Report the advance of a stage (written at most once a second, and at its end)

        Args:
            stage (str): stage label
            done (float): units done
            total (float): units in the stage
        Returns:
            None
        """
        now = self.clock()
        done = min(done, total) if total > 0 else done
        if stage != self.stage:
            self.stage, self.stage_started = stage, now
        finished = total > 0 and done >= total
        if not finished and now - self.last_write < WRITE_INTERVAL_SECONDS:
            return
        fraction = min(1.0, done / total) if total > 0 else None
        self.write(self.numbered(stage, fraction, estimate(done, total, now - self.stage_started)))

    def write(self, progress: Progress) -> None:
        """
        Replace the file atomically

        Args:
            progress (Progress): progress
        Returns:
            None
        """
        self.last_write = self.clock()
        if self.path is None:
            return
        temporary = self.path.with_suffix(".tmp")
        try:
            temporary.write_text(json.dumps(asdict(progress)))
            os.replace(temporary, self.path)
        except OSError:
            logger.warning("Cannot write progress to %s", self.path)


def read_progress(path: Path) -> Optional[Dict[str, object]]:
    """
    Read the progress of a running pass

    Args:
        path (Path): progress file
    Returns:
        Optional[Dict[str, object]]: {stage, fraction, eta_seconds}, None when absent or unreadable
    """
    try:
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None
