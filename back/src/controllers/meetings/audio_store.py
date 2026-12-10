"""Meeting audio on disk: a WAV file grown chunk by chunk, always playable."""

import os
import struct
from pathlib import Path
from typing import List

import numpy as np
from numpy.typing import NDArray

SAMPLE_RATE = 16000
CHANNELS = 1
SAMPLE_WIDTH = 2  # bytes, signed 16-bit little endian
BYTES_PER_SECOND = SAMPLE_RATE * CHANNELS * SAMPLE_WIDTH
WAV_HEADER_BYTES = 44
BITS_PER_BYTE = 8
PCM_FORMAT = 1
FMT_CHUNK_BYTES = 16
RIFF_SIZE_OFFSET = 4
DATA_SIZE_OFFSET = 40
# RIFF size counts everything after its own field: header minus 8 bytes, plus data.
RIFF_EXTRA_BYTES = WAV_HEADER_BYTES - 8
INT16_SCALE = 32768.0
PENDING_DIR = "pending"
PENDING_SUFFIX = ".pcm"
CHUNK_NAME_FORMAT = "{:08d}" + PENDING_SUFFIX
LIVE_AUDIO_NAME = "audio.wav"


def wav_header(data_bytes: int) -> bytes:
    """
    Build the 44-byte header of a 16 kHz mono 16-bit PCM WAV file

    Args:
        data_bytes (int): size of the PCM data
    Returns:
        bytes: header
    """
    return struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        RIFF_EXTRA_BYTES + data_bytes,
        b"WAVE",
        b"fmt ",
        FMT_CHUNK_BYTES,
        PCM_FORMAT,
        CHANNELS,
        SAMPLE_RATE,
        BYTES_PER_SECOND,
        CHANNELS * SAMPLE_WIDTH,
        SAMPLE_WIDTH * BITS_PER_BYTE,
        b"data",
        data_bytes,
    )


def append_pcm(path: Path, data: bytes, written_bytes: int) -> int:
    """
    Append PCM data to a WAV file and update its header, synced to disk

    The file is first cut to the data size already recorded, so a chunk half written
    before a crash is never kept twice.

    Args:
        path (Path): WAV file, created when missing
        data (bytes): PCM chunk
        written_bytes (int): PCM bytes recorded so far
    Returns:
        int: PCM bytes after the append
    """
    if not path.exists():
        path.write_bytes(wav_header(0))
    total = written_bytes + len(data)
    with path.open("r+b") as file:
        file.truncate(WAV_HEADER_BYTES + written_bytes)
        file.seek(0, os.SEEK_END)
        file.write(data)
        file.seek(RIFF_SIZE_OFFSET)
        file.write(struct.pack("<I", RIFF_EXTRA_BYTES + total))
        file.seek(DATA_SIZE_OFFSET)
        file.write(struct.pack("<I", total))
        file.flush()
        os.fsync(file.fileno())
    return total


def read_samples(path: Path, start: float, end_bytes: int) -> NDArray[np.float32]:
    """
    Read WAV samples from a position to a data size, as floats in [-1, 1]

    Args:
        path (Path): WAV file written by append_pcm
        start (float): first second to read
        end_bytes (int): PCM bytes to read up to
    Returns:
        NDArray[np.float32]: mono samples
    """
    first = min(int(start * SAMPLE_RATE) * SAMPLE_WIDTH, end_bytes)
    with path.open("rb") as file:
        file.seek(WAV_HEADER_BYTES + first)
        raw = file.read(end_bytes - first)
    usable = len(raw) - len(raw) % SAMPLE_WIDTH
    return np.frombuffer(raw[:usable], dtype="<i2").astype(np.float32) / INT16_SCALE


def seconds_of(data_bytes: int) -> float:
    """
    Convert a PCM data size to a duration

    Args:
        data_bytes (int): PCM bytes
    Returns:
        float: seconds
    """
    return data_bytes / BYTES_PER_SECOND


def pending_path(folder: Path, sequence: int) -> Path:
    """
    Get the file of a chunk received ahead of its turn

    Args:
        folder (Path): meeting folder
        sequence (int): chunk number
    Returns:
        Path: pending chunk file
    """
    return folder / PENDING_DIR / CHUNK_NAME_FORMAT.format(sequence)


def store_pending(folder: Path, sequence: int, data: bytes) -> None:
    """
    Keep a chunk received ahead of its turn (atomic write)

    Args:
        folder (Path): meeting folder
        sequence (int): chunk number
        data (bytes): PCM chunk
    Returns:
        None
    """
    target = pending_path(folder, sequence)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".tmp")
    temporary.write_bytes(data)
    os.replace(temporary, target)


def pending_sequences(folder: Path) -> List[int]:
    """
    List the chunks waiting for an earlier one

    Args:
        folder (Path): meeting folder
    Returns:
        List[int]: chunk numbers, ascending
    """
    directory = folder / PENDING_DIR
    if not directory.is_dir():
        return []
    return sorted(
        int(path.stem) for path in directory.glob(f"*{PENDING_SUFFIX}") if path.stem.isdigit()
    )
