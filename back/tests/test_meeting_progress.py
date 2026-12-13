import json
from pathlib import Path

import pytest

import meeting_process
from controllers.meetings.progress import ProgressFile, estimate, read_progress


class FakeClock:
    """Clock moved by hand."""

    def __init__(self) -> None:
        """Start at 0."""
        self.now = 0.0

    def __call__(self) -> float:
        """
        Read the time

        Returns:
            float: seconds
        """
        return self.now


def test_time_left_follows_the_pace_so_far() -> None:
    assert estimate(30.0, 300.0, 10.0) == pytest.approx(90.0)
    assert estimate(1.0, 300.0, 10.0) is None
    assert estimate(0.0, 0.0, 10.0) is None


def test_progress_is_written_at_most_once_a_second(tmp_path: Path) -> None:
    clock = FakeClock()
    path = tmp_path / "progress.json"
    progress = ProgressFile(path, clock)
    progress.start("Loading")
    assert read_progress(path) == {
        "stage": "Loading",
        "fraction": None,
        "eta_seconds": None,
        "step": None,
        "steps": None,
        "plan": None,
    }
    clock.now = 10.0
    progress.report("Transcribing", 50.0, 100.0)
    clock.now = 10.5
    progress.report("Transcribing", 60.0, 100.0)
    assert json.loads(path.read_text())["fraction"] == 0.5
    clock.now = 20.0
    progress.report("Transcribing", 75.0, 100.0)
    written = read_progress(path)
    assert written is not None and written["fraction"] == 0.75
    assert written["eta_seconds"] == pytest.approx(10 / 75 * 25)


def test_end_of_a_stage_is_always_written(tmp_path: Path) -> None:
    clock = FakeClock()
    path = tmp_path / "progress.json"
    progress = ProgressFile(path, clock)
    progress.report("Detecting speakers", 1, 4)
    clock.now = 0.5
    progress.report("Detecting speakers", 4, 4)
    written = read_progress(path)
    assert written is not None and (written["fraction"], written["eta_seconds"]) == (1.0, 0.0)


def test_missing_or_broken_progress_reads_as_none(tmp_path: Path) -> None:
    assert read_progress(tmp_path / "none.json") is None
    (tmp_path / "bad.json").write_text("{")
    assert read_progress(tmp_path / "bad.json") is None
    assert ProgressFile(None).report("x", 1, 2) is None


def test_stages_are_numbered_from_the_plan(tmp_path: Path) -> None:
    path = tmp_path / "progress.json"
    progress = ProgressFile(path, FakeClock(), plan=["Reading", "Transcribing", "Saving"])
    progress.start("Transcribing")
    assert read_progress(path) == {
        "stage": "Transcribing",
        "fraction": None,
        "eta_seconds": None,
        "step": 2,
        "steps": 3,
        "plan": ["Reading", "Transcribing", "Saving"],
    }
    progress.start("Surprise")
    written = read_progress(path)
    assert written is not None and written["step"] is None


def test_plan_has_speaker_steps_only_when_detecting_speakers() -> None:
    assert len(meeting_process.plan_of(False)) == 4
    with_speakers = meeting_process.plan_of(True)
    assert len(with_speakers) == 10
    assert with_speakers[-2] == meeting_process.VOICES
    assert with_speakers[6] == "Detecting speakers: comparing voices"
