"""Speech models of meetings: Whisper and pyannote loading (3.x and 4.x), token and cache tools."""

import logging
import os
import threading
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Sequence, Tuple, TypeVar

import numpy as np
from numpy.typing import NDArray

from controllers.meetings.audio_store import SAMPLE_RATE
from controllers.meetings.transcript import Turn, Word

logger = logging.getLogger(__name__)

WHISPER_MODELS = ("tiny", "base", "small", "medium", "large-v3-turbo", "large-v3")
DEFAULT_WHISPER_MODEL = "small"
DIARIZATION_31 = "pyannote/speaker-diarization-3.1"
DIARIZATION_COMMUNITY = "pyannote/speaker-diarization-community-1"
PYANNOTE_MODELS = (DIARIZATION_31, DIARIZATION_COMMUNITY)
DEFAULT_PYANNOTE_MODEL = DIARIZATION_31
# Voice embedding model of live speakers (not gated).
EMBEDDING_MODEL = "pyannote/wespeaker-voxceleb-resnet34-LM"
# Gated repositories whose terms the token owner must accept, per pipeline.
TERMS_REPOS: Dict[str, Tuple[str, ...]] = {
    DIARIZATION_31: (DIARIZATION_31, "pyannote/segmentation-3.0"),
    DIARIZATION_COMMUNITY: (DIARIZATION_COMMUNITY,),
}
# Repositories downloaded for a pipeline (terms repos plus their dependencies).
PIPELINE_REPOS: Dict[str, Tuple[str, ...]] = {
    DIARIZATION_31: (*TERMS_REPOS[DIARIZATION_31], EMBEDDING_MODEL),
    DIARIZATION_COMMUNITY: TERMS_REPOS[DIARIZATION_COMMUNITY],
}
HF_URL = "https://huggingface.co"
CACHED_REPO_MARKERS = ("whisper", "pyannote", "wespeaker")
CUDA_DEVICE_FILE = "/dev/nvidia0"
CPU_COMPUTE_TYPE = "int8"
GPU_COMPUTE_TYPE = "float16"

T = TypeVar("T")
Samples = NDArray[np.float32]
# (seconds done, total seconds)
Progress = Callable[[float, float], None]
# pyannote hook: hook(step_name, step_artifact, file=None, total=None, completed=None)
StepHook = Callable[..., None]


class ModelUnavailableError(RuntimeError):
    """Raised when a model cannot be loaded (missing token, terms not accepted, download error)."""


def has_cuda() -> bool:
    """
    Tell whether an NVIDIA GPU is visible in the container

    Returns:
        bool: True when /dev/nvidia0 exists
    """
    return os.path.exists(CUDA_DEVICE_FILE)


def pick(value: object, allowed: Sequence[str], default: str) -> str:
    """
    Keep a setting value when allowed, else the default

    Args:
        value (object): stored setting
        allowed (Sequence[str]): accepted values
        default (str): fallback
    Returns:
        str: value to use
    """
    return value if isinstance(value, str) and value in allowed else default


def allow_pyannote_checkpoints() -> None:
    """
    Allowlist the classes pickled in pyannote 3.x checkpoints (torch 2.6+ loads weights only)

    Returns:
        None
    """
    import torch

    try:
        from pyannote.audio.core.task import Problem, Resolution, Specifications
    except ImportError:
        return
    torch.serialization.add_safe_globals(
        [torch.torch_version.TorchVersion, Problem, Resolution, Specifications]
    )


def load_pretrained(loader: Callable[..., Optional[T]], repo: str, token: str) -> T:
    """
    Load a pyannote checkpoint with the token keyword of 4.x, else of 3.x

    Args:
        loader (Callable[..., Optional[T]]): from_pretrained method (None on failure in 3.x)
        repo (str): Hugging Face repository
        token (str): Hugging Face token
    Returns:
        T: loaded object
    Raises:
        ModelUnavailableError: when pyannote returns nothing (gated or missing)
    """
    allow_pyannote_checkpoints()
    try:
        loaded = loader(repo, token=token)
    except TypeError:
        loaded = loader(repo, use_auth_token=token)
    if loaded is None:
        raise ModelUnavailableError(
            f"Could not load {repo}: check the token and accept the terms on {HF_URL}/{repo}."
        )
    return loaded


# MARK: Whisper


class WhisperCache:
    """Whisper model kept in memory between live passes, reloaded when the setting changes."""

    lock = threading.Lock()
    name: Optional[str] = None
    model: Optional[object] = None

    @classmethod
    def get(cls, name: str) -> object:
        """
        Get the loaded Whisper model, loading it on first use

        Args:
            name (str): model size
        Returns:
            object: faster_whisper.WhisperModel
        """
        with cls.lock:
            if cls.model is None or cls.name != name:
                cls.model = load_whisper(name)
                cls.name = name
            return cls.model

    @classmethod
    def clear(cls) -> None:
        """
        Drop the loaded model (refetch, setting change)

        Returns:
            None
        """
        with cls.lock:
            cls.model, cls.name = None, None


def load_whisper(name: str) -> object:
    """
    Load a faster-whisper model on the GPU when present, else on the CPU (int8)

    Args:
        name (str): model size
    Returns:
        object: faster_whisper.WhisperModel
    """
    from faster_whisper import WhisperModel

    if has_cuda():
        return WhisperModel(name, device="cuda", compute_type=GPU_COMPUTE_TYPE)
    return WhisperModel(name, device="cpu", compute_type=CPU_COMPUTE_TYPE)


def transcribe_words(
    model: object,
    audio: Samples,
    language: Optional[str],
    prompt: Optional[str] = None,
    progress: Optional[Progress] = None,
) -> Tuple[List[Word], str]:
    """
    Transcribe samples into timed words

    Args:
        model (object): faster_whisper.WhisperModel
        audio (Samples): 16 kHz mono samples
        language (Optional[str]): language code, None to detect
        prompt (Optional[str]): previous text, helps continuity
        progress (Optional[Progress]): called with (seconds done, total seconds) per segment
    Returns:
        Tuple[List[Word], str]: words (times from the audio start), detected language
    """
    segments, info = model.transcribe(  # type: ignore[attr-defined]
        audio,
        language=language or None,
        word_timestamps=True,
        vad_filter=True,
        initial_prompt=prompt or None,
        condition_on_previous_text=False,
    )
    words: List[Word] = []
    for segment in segments:
        words.extend(Word(float(word.start), float(word.end), str(word.word)) for word in segment.words or [])
        if progress is not None:
            progress(float(segment.end), float(info.duration))
    return words, str(info.language)


# MARK: pyannote


def as_waveform(audio: Samples) -> Dict[str, object]:
    """
    Wrap samples as the in-memory audio pyannote accepts (no file decoding needed)

    Args:
        audio (Samples): 16 kHz mono samples
    Returns:
        Dict[str, object]: {"waveform": (1, n) tensor, "sample_rate": 16000}
    """
    import torch

    return {"waveform": torch.from_numpy(audio).unsqueeze(0), "sample_rate": SAMPLE_RATE}


def load_pipeline(name: str, token: str) -> object:
    """
    Load a diarization pipeline, on the GPU when present

    Args:
        name (str): pipeline repository
        token (str): Hugging Face token
    Returns:
        object: pyannote.audio.Pipeline
    """
    import torch
    from pyannote.audio import Pipeline

    pipeline = load_pretrained(Pipeline.from_pretrained, name, token)
    if has_cuda():
        pipeline.to(torch.device("cuda"))
    return pipeline


def diarize(pipeline: object, audio: Samples, hook: Optional[StepHook] = None) -> List[Turn]:
    """
    Find who speaks when

    Args:
        pipeline (object): pyannote.audio.Pipeline
        audio (Samples): 16 kHz mono samples
        hook (Optional[StepHook]): pyannote progress hook (step name, artifact, total, completed)
    Returns:
        List[Turn]: speaker turns in time order
    """
    output = pipeline(as_waveform(audio), hook=hook)  # type: ignore[operator]
    # pyannote 4.x wraps the annotation; 3.x returns it directly.
    annotation = getattr(output, "speaker_diarization", output)
    turns = [
        Turn(float(segment.start), float(segment.end), str(speaker))
        for segment, _, speaker in annotation.itertracks(yield_label=True)
    ]
    return sorted(turns, key=lambda turn: turn.start)


def load_embedding(token: str) -> Callable[[Samples], NDArray[np.float64]]:
    """
    Load the voice embedding model used to tell live speakers apart

    Args:
        token (str): Hugging Face token
    Returns:
        Callable[[Samples], NDArray[np.float64]]: samples → embedding vector
    """
    from pyannote.audio import Inference, Model

    model = load_pretrained(Model.from_pretrained, EMBEDDING_MODEL, token)
    inference = Inference(model, window="whole")

    def embed(audio: Samples) -> NDArray[np.float64]:
        """
        Compute the voice embedding of a segment

        Args:
            audio (Samples): 16 kHz mono samples
        Returns:
            NDArray[np.float64]: flat embedding
        """
        return np.asarray(inference(as_waveform(audio)), dtype=np.float64).ravel()

    return embed


# MARK: Token and cache


@dataclass(frozen=True)
class RepoAccess:
    """Access of the token to one gated repository."""

    repo: str
    url: str
    ok: bool
    message: str


def terms_pages(pipeline: str) -> List[str]:
    """
    List the pages whose terms must be accepted for a pipeline

    Args:
        pipeline (str): pipeline repository
    Returns:
        List[str]: Hugging Face URLs
    """
    return [f"{HF_URL}/{repo}" for repo in TERMS_REPOS.get(pipeline, ())]


def check_repo(repo: str, token: str) -> RepoAccess:
    """
    Check that a token can download a gated repository

    Args:
        repo (str): repository
        token (str): Hugging Face token
    Returns:
        RepoAccess: access result
    """
    from huggingface_hub import HfApi
    from huggingface_hub.utils import (
        GatedRepoError,
        HfHubHTTPError,
        RepositoryNotFoundError,
    )

    url = f"{HF_URL}/{repo}"
    try:
        HfApi().auth_check(repo, token=token)
    except GatedRepoError:
        return RepoAccess(repo, url, False, "Terms not accepted: open the page and accept them.")
    except RepositoryNotFoundError:
        return RepoAccess(repo, url, False, "Repository not found or token refused.")
    except HfHubHTTPError as error:
        return RepoAccess(repo, url, False, f"Hugging Face error: {error}")
    return RepoAccess(repo, url, True, "Access granted.")


def check_token(token: str, pipeline: str) -> Tuple[Optional[str], List[RepoAccess]]:
    """
    Check a token: its owner, then its access to the gated repos of a pipeline

    Args:
        token (str): Hugging Face token
        pipeline (str): pipeline repository
    Returns:
        Tuple[Optional[str], List[RepoAccess]]: user name (None when the token is refused), accesses
    """
    from huggingface_hub import HfApi
    from huggingface_hub.utils import HfHubHTTPError

    try:
        user = str(HfApi().whoami(token=token).get("name", ""))
    except HfHubHTTPError:
        return None, []
    return user, [check_repo(repo, token) for repo in TERMS_REPOS.get(pipeline, ())]


@dataclass(frozen=True)
class CachedModel:
    """Model stored in the Hugging Face cache."""

    repo: str
    size: int
    files: int
    last_modified: float


def is_meeting_repo(repo: str) -> bool:
    """
    Tell whether a cached repository belongs to meetings (Whisper or pyannote)

    Args:
        repo (str): repository id
    Returns:
        bool: True for speech models
    """
    lowered = repo.lower()
    return any(marker in lowered for marker in CACHED_REPO_MARKERS)


def cached_models() -> List[CachedModel]:
    """
    List the meeting models in the Hugging Face cache

    Returns:
        List[CachedModel]: models, largest first
    """
    from huggingface_hub import scan_cache_dir
    from huggingface_hub.utils import CacheNotFound

    try:
        info = scan_cache_dir()
    except CacheNotFound:
        return []
    models = [
        CachedModel(repo.repo_id, repo.size_on_disk, repo.nb_files, repo.last_modified)
        for repo in info.repos
        if is_meeting_repo(repo.repo_id)
    ]
    return sorted(models, key=lambda model: model.size, reverse=True)


def fetch_models(whisper: str, pipeline: str, token: str, report: Callable[[str], None]) -> None:
    """
    Download (or update) the Whisper model and the pyannote repositories

    Args:
        whisper (str): Whisper model size
        pipeline (str): pipeline repository
        token (str): Hugging Face token, empty to skip pyannote
        report (Callable[[str], None]): receives the current step
    Returns:
        None
    """
    from faster_whisper import download_model
    from huggingface_hub import snapshot_download

    report(f"Downloading Whisper {whisper}")
    download_model(whisper)
    if not token:
        report("No Hugging Face token: pyannote models skipped")
        return
    for repo in PIPELINE_REPOS.get(pipeline, ()):
        report(f"Downloading {repo}")
        snapshot_download(repo, token=token)
