"""Waveform peaks of meeting audio (timeline view), decoded in a stream and cached per file version."""

import json
import logging
from pathlib import Path
from types import ModuleType
from typing import List

import numpy as np

from controllers.meetings.audio_store import SAMPLE_RATE

logger = logging.getLogger(__name__)

PEAKS_PER_SECOND = 10
SAMPLES_PER_PEAK = SAMPLE_RATE // PEAKS_PER_SECOND
INT16_SCALE = 32768.0
PEAK_DECIMALS = 3
CACHE_PREFIX = "peaks-"
CACHE_SUFFIX = ".json"


def bucket_peaks(samples: np.ndarray) -> List[float]:
    """
    Reduce 16-bit samples to the loudest value of each bucket, in [0, 1]

    Args:
        samples (np.ndarray): int16 samples, a whole number of buckets
    Returns:
        List[float]: one peak per SAMPLES_PER_PEAK samples
    """
    if samples.size == 0:
        return []
    buckets = np.abs(samples.astype(np.int32)).reshape(-1, SAMPLES_PER_PEAK).max(axis=1)
    return [round(float(value) / INT16_SCALE, PEAK_DECIMALS) for value in buckets]


def compute_peaks(path: Path) -> List[float]:
    """
    Decode any audio or video file at 16 kHz mono and keep PEAKS_PER_SECOND peaks per second

    Args:
        path (Path): audio or video file
    Returns:
        List[float]: peaks in [0, 1]
    Raises:
        ValueError: when the file cannot be decoded
    """
    import av

    try:
        return decode_peaks(av, path)
    except av.error.FFmpegError as error:
        raise ValueError(str(error)) from error


def decode_peaks(av: ModuleType, path: Path) -> List[float]:
    """
    Stream-decode a file into peaks

    Args:
        av (ModuleType): the PyAV module
        path (Path): audio or video file
    Returns:
        List[float]: peaks in [0, 1]
    """
    peaks: List[float] = []
    pending = np.zeros(0, dtype=np.int16)
    resampler = av.AudioResampler(format="s16", layout="mono", rate=SAMPLE_RATE)
    with av.open(str(path)) as container:
        for frame in container.decode(audio=0):
            for converted in resampler.resample(frame):
                pending = np.concatenate([pending, converted.to_ndarray().ravel()])
                whole = pending.size - pending.size % SAMPLES_PER_PEAK
                peaks.extend(bucket_peaks(pending[:whole]))
                pending = pending[whole:]
    if pending.size:
        padded = np.zeros(SAMPLES_PER_PEAK, dtype=np.int16)
        padded[: pending.size] = pending
        peaks.extend(bucket_peaks(padded))
    return peaks


def cache_name(path: Path) -> str:
    """
    Name the cache of a file version (changes with its size or modification time)

    Args:
        path (Path): audio file
    Returns:
        str: cache file name
    """
    stat = path.stat()
    return f"{CACHE_PREFIX}{stat.st_mtime_ns}-{stat.st_size}{CACHE_SUFFIX}"


def cached_peaks(path: Path, cache_dir: Path) -> List[float]:
    """
    Get the peaks of a file, computed once per file version

    Args:
        path (Path): audio or video file
        cache_dir (Path): meeting folder holding the cache
    Returns:
        List[float]: peaks in [0, 1]
    """
    cache = cache_dir / cache_name(path)
    if cache.is_file():
        try:
            return [float(value) for value in json.loads(cache.read_text())]
        except (json.JSONDecodeError, TypeError, ValueError):
            logger.warning("Unreadable peaks cache %s, computing again", cache)
    peaks = compute_peaks(path)
    cache_dir.mkdir(parents=True, exist_ok=True)
    for old in cache_dir.glob(f"{CACHE_PREFIX}*{CACHE_SUFFIX}"):
        old.unlink(missing_ok=True)
    cache.write_text(json.dumps(peaks))
    return peaks
