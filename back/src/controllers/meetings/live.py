"""Live transcription: a worker thread re-transcribes the end of each recording every few seconds."""

import logging
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, ClassVar, Dict, List, Optional

import numpy as np
from numpy.typing import NDArray

from controllers.meetings import models, store
from controllers.meetings.audio_store import SAMPLE_RATE, read_samples, seconds_of
from controllers.meetings.speakers import OnlineSpeakers
from controllers.meetings.transcript import LiveAgreement, Segment, Word, join_words

logger = logging.getLogger(__name__)

# New audio needed before another pass.
MIN_NEW_SECONDS = 2.0
WORKER_IDLE_SECONDS = 0.5
# Buffer with nothing heard: drop its start, keep this much for a word being said.
SILENCE_KEEP_SECONDS = 2.0
MAX_SILENT_BUFFER_SECONDS = 20.0
# Shorter segments are too short for a reliable voice embedding.
MIN_EMBEDDING_SECONDS = 1.0
PROMPT_CHARACTERS = 200
# Sessions without audio for this long leave memory.
IDLE_SESSION_SECONDS = 600.0

Embedder = Callable[[NDArray[np.float32]], NDArray[np.float64]]
SettingReader = Callable[[str], object]


def first_free_index(segments: List[Segment]) -> int:
    """
    Get the first speaker number not used by stored live lines (after a restart)

    Args:
        segments (List[Segment]): stored lines
    Returns:
        int: next speaker number
    """
    numbers = [
        int(segment.speaker.rsplit("_", 1)[-1])
        for segment in segments
        if segment.speaker and segment.speaker.rsplit("_", 1)[-1].isdigit()
    ]
    return max(numbers, default=-1) + 1


@dataclass
class LiveSession:
    """Live transcription state of one recording."""

    meeting_id: str
    path: Path
    segments: List[Segment]
    agreement: LiveAgreement
    speakers: OnlineSpeakers
    audio_bytes: int = 0
    done_bytes: int = 0
    last_audio: float = field(default_factory=time.monotonic)
    # Held during a pass, so stopping never interleaves with one.
    busy: threading.Lock = field(default_factory=threading.Lock)

    @property
    def tentative(self) -> str:
        """
        Get the words heard but not confirmed yet

        Returns:
            str: text
        """
        return join_words(self.agreement.open_words + self.agreement.hypothesis)

    @property
    def prompt(self) -> str:
        """
        Get the end of the confirmed text, given to Whisper for continuity

        Returns:
            str: text
        """
        return " ".join(segment.text for segment in self.segments[-3:])[-PROMPT_CHARACTERS:]


def new_session(meeting_id: str) -> LiveSession:
    """
    Start a session, resuming after the stored live lines

    Args:
        meeting_id (str): meeting id
    Returns:
        LiveSession: session
    """
    meeting = store.get_meeting(meeting_id)
    segments = store.load_segments(meeting.live_segments)
    start = segments[-1].end if segments else 0.0
    return LiveSession(
        meeting_id=meeting_id,
        path=store.audio_path(meeting),
        segments=segments,
        agreement=LiveAgreement(buffer_start=start),
        speakers=OnlineSpeakers(first_index=first_free_index(segments)),
        audio_bytes=meeting.audio_bytes,
    )


class LiveTranscriber:
    """Worker thread running live passes over the recordings receiving audio."""

    lock = threading.Lock()
    sessions: ClassVar[Dict[str, LiveSession]] = {}
    thread: Optional[threading.Thread] = None
    get_setting: Optional[SettingReader] = None
    embedder: Optional[Embedder] = None
    embedder_failed = False

    @classmethod
    def start(cls, get_setting: SettingReader) -> None:
        """
        Start the worker thread

        Args:
            get_setting (SettingReader): setting reader
        Returns:
            None
        """
        cls.get_setting = get_setting
        cls.thread = threading.Thread(target=cls.run, name="MEETING_LIVE", daemon=True)
        cls.thread.start()

    @classmethod
    def audio_added(cls, meeting_id: str, audio_bytes: int) -> None:
        """
        Tell the worker a recording grew

        Args:
            meeting_id (str): meeting id
            audio_bytes (int): PCM bytes now on disk
        Returns:
            None
        """
        with cls.lock:
            session = cls.sessions.get(meeting_id)
            if session is None:
                session = new_session(meeting_id)
                cls.sessions[meeting_id] = session
            session.audio_bytes = max(session.audio_bytes, audio_bytes)
            session.last_audio = time.monotonic()

    @classmethod
    def tentative(cls, meeting_id: str) -> str:
        """
        Get the unconfirmed words of a recording

        Args:
            meeting_id (str): meeting id
        Returns:
            str: text, empty without a session
        """
        with cls.lock:
            session = cls.sessions.get(meeting_id)
            return session.tentative if session else ""

    @classmethod
    def stop(cls, meeting_id: str) -> None:
        """
        Confirm the pending words of a recording and forget it

        Args:
            meeting_id (str): meeting id
        Returns:
            None
        """
        with cls.lock:
            session = cls.sessions.pop(meeting_id, None)
        if session is None:
            return
        with session.busy:
            start = session.agreement.buffer_start
            words = session.agreement.flush()
            if words:
                audio = read_samples(session.path, start, session.audio_bytes)
                cls.add_segments(session, [words], audio, start)

    @classmethod
    def forget(cls, meeting_id: str) -> None:
        """
        Drop a session without saving (meeting deleted)

        Args:
            meeting_id (str): meeting id
        Returns:
            None
        """
        with cls.lock:
            cls.sessions.pop(meeting_id, None)

    @classmethod
    def run(cls) -> None:
        """
        Run passes forever; an error is logged, never kills the worker

        Returns:
            None
        """
        while True:
            session = cls.next_session()
            if session is None:
                time.sleep(WORKER_IDLE_SECONDS)
                continue
            try:
                with session.busy:
                    cls.step(session)
            except Exception:  # logged; the worker must survive any pass
                logger.exception("Live pass failed for meeting %s", session.meeting_id)
                session.done_bytes = session.audio_bytes

    @classmethod
    def next_session(cls) -> Optional[LiveSession]:
        """
        Pick the session with the most new audio, dropping idle ones

        Returns:
            Optional[LiveSession]: session to process, None when none is due
        """
        now = time.monotonic()
        with cls.lock:
            for meeting_id, session in list(cls.sessions.items()):
                if now - session.last_audio > IDLE_SESSION_SECONDS:
                    del cls.sessions[meeting_id]
            due = [
                session
                for session in cls.sessions.values()
                if seconds_of(session.audio_bytes - session.done_bytes) >= MIN_NEW_SECONDS
            ]
        return max(due, key=lambda item: item.audio_bytes - item.done_bytes, default=None)

    @classmethod
    def setting(cls, key: str) -> object:
        """
        Read a setting

        Args:
            key (str): setting key
        Returns:
            object: value, None before start
        """
        return cls.get_setting(key) if cls.get_setting else None

    @classmethod
    def step(cls, session: LiveSession) -> None:
        """
        Run one pass over the unconfirmed end of a recording

        Args:
            session (LiveSession): session
        Returns:
            None
        """
        end_bytes = session.audio_bytes
        start = session.agreement.buffer_start
        audio = read_samples(session.path, start, end_bytes)
        name = models.pick(
            cls.setting("meeting_whisper_model"), models.WHISPER_MODELS, models.DEFAULT_WHISPER_MODEL
        )
        language = cls.setting("meeting_language")
        words, _ = models.transcribe_words(
            models.WhisperCache.get(name),
            audio,
            language if isinstance(language, str) else None,
            session.prompt,
        )
        shifted = [Word(word.start + start, word.end + start, word.text) for word in words]
        closed = session.agreement.update(shifted)
        if not shifted and seconds_of(end_bytes) - start > MAX_SILENT_BUFFER_SECONDS:
            session.agreement.skip_to(seconds_of(end_bytes) - SILENCE_KEEP_SECONDS)
        session.done_bytes = end_bytes
        if closed:
            cls.add_segments(session, closed, audio, start)

    @classmethod
    def add_segments(
        cls,
        session: LiveSession,
        closed: List[List[Word]],
        audio: NDArray[np.float32],
        offset: float,
    ) -> None:
        """
        Give closed segments a speaker and store them

        Args:
            session (LiveSession): session
            closed (List[List[Word]]): words of each closed segment
            audio (NDArray[np.float32]): buffer samples
            offset (float): buffer start in seconds
        Returns:
            None
        """
        for words in closed:
            first, last = words[0].start, words[-1].end
            clip = audio[int((first - offset) * SAMPLE_RATE) : int((last - offset) * SAMPLE_RATE)]
            speaker = cls.speaker_of(session, clip)
            session.segments.append(Segment(first, last, join_words(words), speaker))
        store.store_live_segments(session.meeting_id, session.segments)

    @classmethod
    def speaker_of(cls, session: LiveSession, clip: NDArray[np.float32]) -> Optional[str]:
        """
        Guess the speaker of a segment from its voice; short ones keep the previous speaker

        Args:
            session (LiveSession): session
            clip (NDArray[np.float32]): segment samples
        Returns:
            Optional[str]: speaker label, None when unknown
        """
        previous = session.segments[-1].speaker if session.segments else None
        embedder = cls.load_embedder()
        if embedder is None or len(clip) < MIN_EMBEDDING_SECONDS * SAMPLE_RATE:
            return previous
        return session.speakers.assign(embedder(clip)) or previous

    @classmethod
    def load_embedder(cls) -> Optional[Embedder]:
        """
        Load the voice embedding model once (public model: works without token)

        Returns:
            Optional[Embedder]: embedder, None after a load failure
        """
        if cls.embedder is not None or cls.embedder_failed:
            return cls.embedder
        token = cls.setting("meeting_hf_token")
        try:
            cls.embedder = models.load_embedding(token if isinstance(token, str) else "")
        except (models.ModelUnavailableError, OSError, RuntimeError, ImportError):
            logger.exception("Live speakers off: voice embedding model unavailable")
            cls.embedder_failed = True
        return cls.embedder

    @classmethod
    def reset_models(cls) -> None:
        """
        Forget loaded models and past load failures (token or model changed)

        Returns:
            None
        """
        models.WhisperCache.clear()
        cls.embedder = None
        cls.embedder_failed = False
