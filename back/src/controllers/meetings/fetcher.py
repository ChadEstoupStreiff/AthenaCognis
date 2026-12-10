"""Background download of the meeting models (Settings › Meetings › Refetch models)."""

import logging
import threading
from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Optional

from controllers.meetings import models

logger = logging.getLogger(__name__)

AfterFetch = Callable[[], None]


@dataclass(frozen=True)
class FetchState:
    """Progress of the last model download."""

    running: bool
    step: str
    error: Optional[str]
    finished: Optional[str]


class ModelFetcher:
    """Single download thread with a progress state."""

    lock = threading.Lock()
    state = FetchState(running=False, step="", error=None, finished=None)

    @classmethod
    def report(cls, step: str) -> None:
        """
        Record the current download step

        Args:
            step (str): step description
        Returns:
            None
        """
        logger.info("Meeting models >> %s", step)
        with cls.lock:
            cls.state = FetchState(True, step, None, None)

    @classmethod
    def start(cls, whisper: str, pipeline: str, token: str, after: AfterFetch) -> bool:
        """
        Start downloading the models unless a download runs

        Args:
            whisper (str): Whisper model size
            pipeline (str): pyannote pipeline
            token (str): Hugging Face token
            after (AfterFetch): called once the download succeeded
        Returns:
            bool: False when a download already runs
        """
        with cls.lock:
            if cls.state.running:
                return False
            cls.state = FetchState(True, "Starting", None, None)
        thread = threading.Thread(
            target=cls.run, args=(whisper, pipeline, token, after), name="MEETING_MODELS", daemon=True
        )
        thread.start()
        return True

    @classmethod
    def run(cls, whisper: str, pipeline: str, token: str, after: AfterFetch) -> None:
        """
        Download the models and record the outcome

        Args:
            whisper (str): Whisper model size
            pipeline (str): pyannote pipeline
            token (str): Hugging Face token
            after (AfterFetch): called once the download succeeded
        Returns:
            None
        """
        error: Optional[str] = None
        try:
            models.fetch_models(whisper, pipeline, token, cls.report)
            after()
        except (OSError, RuntimeError, ValueError, ImportError) as failure:
            logger.exception("Meeting models download failed")
            error = str(failure)
        with cls.lock:
            step = "Failed" if error else "Done"
            cls.state = FetchState(False, step, error, datetime.now().isoformat())
