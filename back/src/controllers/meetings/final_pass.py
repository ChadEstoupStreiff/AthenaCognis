"""Full transcription + diarization of an audio or video file, run in a subprocess.

Shared by meetings (meeting_* settings) and library transcription (transcription_* settings).
"""

import json
import os
import subprocess
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Callable, Dict, List, Optional

from controllers.meetings import models
from controllers.meetings.progress import PROGRESS_ENV
from controllers.meetings.transcript import (
    Segment,
    Turn,
    segment_from_dict,
    turn_from_dict,
)
from controllers.meetings.voiceprints import Vector, load_vector

SCRIPT = Path("/app/meeting_process.py")
PYTHON_EXECUTABLE = "python3"
TOKEN_ENV = "HF_TOKEN"
TOKEN_SETTING = "meeting_hf_token"
STDERR_TAIL_CHARACTERS = 2000
READ_BLOCK_BYTES = 4096
# Pipeline argument meaning "no speaker detection".
NO_DIARIZATION = ""
# Whisper argument meaning "speakers only": no transcription, turns in the output.
SPEAKERS_ONLY = ""

SettingReader = Callable[[str], object]


@dataclass(frozen=True)
class FinalPassConfig:
    """Models of one final pass."""

    whisper: str
    language: str
    # pyannote pipeline, NO_DIARIZATION to skip speakers.
    pipeline: str
    token: str


@dataclass(frozen=True)
class FinalResult:
    """Output of the final pass script."""

    language: Optional[str]
    duration: float
    segments: List[Segment]
    warnings: List[str]
    # Speaker turns (speakers-only runs).
    turns: List[Turn] = field(default_factory=list)
    # Voice vector per speaker label.
    voices: Dict[str, Vector] = field(default_factory=dict)


def text_of(get_setting: SettingReader, key: str) -> str:
    """
    Read a text setting

    Args:
        get_setting (SettingReader): setting reader
        key (str): setting key
    Returns:
        str: value, empty when unset or not text
    """
    value = get_setting(key)
    return value.strip() if isinstance(value, str) else ""


def config_from(get_setting: SettingReader, prefix: str, diarize: bool = True) -> FinalPassConfig:
    """
    Read the models of a final pass from settings ("<prefix>_model", "_language", "_pyannote_model")

    Args:
        get_setting (SettingReader): setting reader
        prefix (str): "meeting" or "transcription"
        diarize (bool): detect speakers
    Returns:
        FinalPassConfig: models, token shared with meetings
    """
    whisper_key = "meeting_whisper_model" if prefix == "meeting" else f"{prefix}_model"
    whisper = models.pick(get_setting(whisper_key), models.WHISPER_MODELS, models.DEFAULT_WHISPER_MODEL)
    pipeline = models.pick(
        get_setting(f"{prefix}_pyannote_model"), models.PYANNOTE_MODELS, models.DEFAULT_PYANNOTE_MODEL
    )
    return FinalPassConfig(
        whisper=whisper,
        language=text_of(get_setting, f"{prefix}_language"),
        pipeline=pipeline if diarize else NO_DIARIZATION,
        token=text_of(get_setting, TOKEN_SETTING),
    )


def voices_from(raw: object) -> Dict[str, Vector]:
    """
    Read the voice vectors printed by the final pass script

    Args:
        raw (object): {label: [floats]}
    Returns:
        Dict[str, Vector]: vector per label (bad entries dropped)
    """
    if not isinstance(raw, dict):
        return {}
    voices = {str(label): load_vector(vector) for label, vector in raw.items()}
    return {label: vector for label, vector in voices.items() if vector is not None}


def parse_result(stdout: str) -> FinalResult:
    """
    Read the JSON printed on the last line by the final pass script

    Args:
        stdout (str): script output
    Returns:
        FinalResult: result
    Raises:
        ValueError: when the output is not JSON
        TypeError: when the JSON is not a result
    """
    lines = [line for line in stdout.splitlines() if line.strip()]
    if not lines:
        raise ValueError("The final pass printed nothing.")
    try:
        data = json.loads(lines[-1])
    except json.JSONDecodeError as error:
        raise ValueError(f"Unreadable final pass output: {lines[-1][:200]}") from error
    if not isinstance(data, dict) or not isinstance(data.get("segments"), list):
        raise TypeError("The final pass output has no segments.")
    language = data.get("language")
    return FinalResult(
        language=language if isinstance(language, str) else None,
        duration=float(data.get("duration") or 0.0),
        segments=[segment_from_dict(item) for item in data["segments"]],
        warnings=[str(item) for item in data.get("warnings") or []],
        turns=[turn_from_dict(item) for item in data.get("turns") or []],
        voices=voices_from(data.get("voices")),
    )


def relay_stderr(stream: IO[bytes], tail: bytearray) -> None:
    """
    Copy the script's stderr to the backend's (progress bars in the logs), keeping its end

    Args:
        stream (IO[bytes]): script stderr
        tail (bytearray): receives the last STDERR_TAIL_CHARACTERS bytes
    Returns:
        None
    """
    for block in iter(lambda: stream.read1(READ_BLOCK_BYTES), b""):  # type: ignore[attr-defined]
        sys.stderr.buffer.write(block)
        sys.stderr.flush()
        tail.extend(block)
        del tail[:-STDERR_TAIL_CHARACTERS]


def run_final_pass(
    audio: Path, config: FinalPassConfig, progress_file: Optional[Path] = None
) -> FinalResult:
    """
    Run the final pass script in a subprocess (memory is freed when it exits)

    Args:
        audio (Path): audio or video file
        config (FinalPassConfig): models
        progress_file (Optional[Path]): where the script writes its progress, None for nowhere
    Returns:
        FinalResult: result
    Raises:
        RuntimeError: when the script fails
    """
    command = [
        PYTHON_EXECUTABLE,
        str(SCRIPT),
        str(audio),
        config.whisper,
        config.language,
        config.pipeline,
    ]
    environment: Dict[str, str] = {**os.environ, TOKEN_ENV: config.token}
    if progress_file is not None:
        environment[PROGRESS_ENV] = str(progress_file)
    tail = bytearray()
    with subprocess.Popen(
        command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=environment
    ) as process:
        if process.stdout is None or process.stderr is None:
            raise RuntimeError("Final pass pipes did not open.")
        relay = threading.Thread(target=relay_stderr, args=(process.stderr, tail), daemon=True)
        relay.start()
        stdout = process.stdout.read().decode("utf-8", errors="replace")
        process.wait()
        relay.join()
    if process.returncode != 0:
        message = tail.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"Final pass failed with code {process.returncode}: {message}")
    return parse_result(stdout)
