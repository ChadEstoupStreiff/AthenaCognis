"""Retrieval (RAG) index: coverage status, background build and auto-indexing of new summaries."""

import logging
import threading
from dataclasses import dataclass

from controllers.assistant.config import (
    RAG_AUTO_INDEX_KEY,
    RAG_ENABLED_KEY,
    setting_flag,
)
from controllers.SummarizeManager import SummarizeManager
from db import get_db
from db.models import Embedding, Summary

BATCH_SIZE = 64

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class IndexStatus:
    """How much of the library retrieval can find."""

    indexed: int
    indexable: int
    running: bool
    done: int
    total: int
    error: str | None


class RagIndex:
    """Embeddings of summarized files, built in one background thread at a time."""

    _lock = threading.Lock()
    _thread: threading.Thread | None = None
    _done = 0
    _total = 0
    _error: str | None = None

    @staticmethod
    def missing_files() -> list[str]:
        """
        List summarized files without an embedding

        Returns:
            list[str]: files to index
        """
        with get_db() as db:
            summarized: set[str] = {str(file) for (file,) in db.query(Summary.file).all()}
            embedded: set[str] = {str(file) for (file,) in db.query(Embedding.file).all()}
        return sorted(summarized - embedded)

    @classmethod
    def status(cls) -> IndexStatus:
        """
        Report index coverage and build progress

        Returns:
            IndexStatus: status
        """
        with get_db() as db:
            indexable = db.query(Summary.file).count()
            indexed = db.query(Embedding.file).join(Summary, Summary.file == Embedding.file).count()
        with cls._lock:
            running = cls._thread is not None and cls._thread.is_alive()
            return IndexStatus(indexed, indexable, running, cls._done, cls._total, cls._error)

    @classmethod
    def start(cls) -> bool:
        """
        Index every summarized file missing an embedding, in the background

        Returns:
            bool: True when a build started, False when one is already running
        """
        with cls._lock:
            if cls._thread is not None and cls._thread.is_alive():
                return False
            files = cls.missing_files()
            cls._done, cls._total, cls._error = 0, len(files), None
            cls._thread = threading.Thread(target=cls._build, args=(files,), name="rag-index", daemon=True)
            cls._thread.start()
            return True

    @classmethod
    def _build(cls, files: list[str]) -> None:
        """
        Encode files batch by batch, recording progress

        Args:
            files (list[str]): files to index
        Returns:
            None
        """
        from controllers.EmbeddingManager import EmbeddingManager

        try:
            for start in range(0, len(files), BATCH_SIZE):
                batch = files[start : start + BATCH_SIZE]
                EmbeddingManager.batch_generate(batch)
                with cls._lock:
                    cls._done += len(batch)
        except (OSError, RuntimeError, ValueError) as error:
            logger.exception("RAG index build failed")
            with cls._lock:
                cls._error = str(error)

    @staticmethod
    def on_summary(file: str) -> None:
        """
        Refresh the embedding of a file whose summary just finished (when auto-indexing is on)

        Args:
            file (str): summarized file
        Returns:
            None
        """
        if not (setting_flag(RAG_ENABLED_KEY, True) and setting_flag(RAG_AUTO_INDEX_KEY, True)):
            return
        if SummarizeManager.get(file) is None:
            return
        from controllers.EmbeddingManager import EmbeddingManager

        try:
            EmbeddingManager.generate(file)
        except (OSError, RuntimeError, ValueError):
            logger.exception("Could not index %s", file)


SummarizeManager.listeners.append(RagIndex.on_summary)
