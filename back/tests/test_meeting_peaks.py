from pathlib import Path

import numpy as np
import pytest

from controllers.meetings import peaks
from controllers.meetings.audio_store import append_pcm


def test_peaks_follow_loudness_ten_per_second(tmp_path: Path) -> None:
    quiet = np.full(16000, 1000, dtype="<i2")
    loud = np.full(8000, -16384, dtype="<i2")
    audio = tmp_path / "a.wav"
    append_pcm(audio, np.concatenate([quiet, loud]).tobytes(), 0)
    values = peaks.compute_peaks(audio)
    assert len(values) == 15
    assert values[:10] == [0.031] * 10 and values[10:] == [0.5] * 5


def test_peaks_are_cached_per_file_version(tmp_path: Path) -> None:
    audio = tmp_path / "a.wav"
    written = append_pcm(audio, np.zeros(1600, dtype="<i2").tobytes(), 0)
    assert peaks.cached_peaks(audio, tmp_path / "cache") == [0.0]
    append_pcm(audio, np.full(1600, 32767, dtype="<i2").tobytes(), written)
    assert peaks.cached_peaks(audio, tmp_path / "cache") == [0.0, 1.0]
    assert len(list((tmp_path / "cache").glob("peaks-*.json"))) == 1


def test_no_samples_give_no_peaks() -> None:
    assert peaks.bucket_peaks(np.zeros(0, dtype=np.int16)) == []


def test_undecodable_file_is_a_value_error(tmp_path: Path) -> None:
    broken = tmp_path / "broken.mp3"
    broken.write_bytes(b"not audio")
    with pytest.raises(ValueError):
        peaks.compute_peaks(broken)
