import sys
from pathlib import Path

import pytest

import meeting_process
from controllers import TranscriptionManager as module
from controllers.meetings import final_pass
from controllers.meetings.final_pass import NO_DIARIZATION, FinalPassConfig, FinalResult
from controllers.meetings.progress import ProgressFile, read_progress
from controllers.meetings.transcript import Segment, to_plain_text
from controllers.TranscriptionManager import (
    LOCAL_ENGINES,
    QWEN_ASR_MODELS,
    TranscriptionManager,
)

Calls = list[tuple[Path, tuple[str, ...]]]


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> Calls:
    """
    Record local engine runs instead of starting subprocesses

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        Calls: (script, arguments) of each run
    """
    recorded: Calls = []

    def run(script: Path, *args: str) -> str:
        """
        Record one run

        Args:
            script (Path): script
            *args (str): arguments
        Returns:
            str: fake transcript
        """
        recorded.append((script, args))
        return "hello"

    monkeypatch.setattr(module, "run_python_script", run)
    return recorded


def use_settings(
    monkeypatch: pytest.MonkeyPatch, provider: str, model: str | None
) -> None:
    """
    Set the transcription provider and model settings

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
        provider (str): transcription_type
        model (str | None): transcription_model
    Returns:
        None
    """
    values = {"transcription_type": provider, "transcription_model": model}
    monkeypatch.setattr(
        module, "get_setting", lambda key, default=None: values.get(key, default)
    )


@pytest.mark.parametrize("model", QWEN_ASR_MODELS)
def test_qwen_asr_runs_its_script_with_the_chosen_model(
    monkeypatch: pytest.MonkeyPatch, calls: Calls, model: str
) -> None:
    use_settings(monkeypatch, "qwen_asr", model)
    assert TranscriptionManager.transcribe("/shared/a.mp3") == "hello"
    assert calls == [(LOCAL_ENGINES["qwen_asr"].script, (model, "/shared/a.mp3"))]


def test_qwen_asr_ignores_a_whisper_model_left_in_settings(
    monkeypatch: pytest.MonkeyPatch, calls: Calls
) -> None:
    use_settings(monkeypatch, "qwen_asr", "small")
    TranscriptionManager.transcribe("/shared/a.mp3")
    assert calls[0][1][0] == "Qwen/Qwen3-ASR-0.6B"


def run_settings(monkeypatch: pytest.MonkeyPatch, values: dict[str, object]) -> list[FinalPassConfig]:
    """
    Use settings and record final passes instead of starting the script

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
        values (dict[str, object]): settings
    Returns:
        list[FinalPassConfig]: config of each pass
    """
    monkeypatch.setattr(module, "get_setting", lambda key, default=None: values.get(key, default))
    configs: list[FinalPassConfig] = []

    def run(audio: Path, config: FinalPassConfig) -> FinalResult:
        """
        Record one pass

        Args:
            audio (Path): audio
            config (FinalPassConfig): models
        Returns:
            FinalResult: two lines of one speaker
        """
        configs.append(config)
        lines = [Segment(0.0, 1.0, "Hello.", "SPEAKER_00"), Segment(1.0, 2.0, "Bye.", "SPEAKER_00")]
        return FinalResult("en", 2.0, lines, [])

    monkeypatch.setattr(module, "run_final_pass", run)
    return configs


def test_local_uses_the_meetings_pipeline_with_its_own_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    values: dict[str, object] = {
        "transcription_type": "local",
        "transcription_model": "large-v3-turbo",
        "transcription_language": "fr",
        "transcription_pyannote_model": "pyannote/speaker-diarization-community-1",
        "meeting_whisper_model": "tiny",
        "meeting_hf_token": "hf_x",
    }
    configs = run_settings(monkeypatch, values)
    assert TranscriptionManager.transcribe("/shared/a.mp3") == "[00:00:00] Speaker 1: Hello. Bye."
    assert configs == [
        FinalPassConfig("large-v3-turbo", "fr", "pyannote/speaker-diarization-community-1", "hf_x")
    ]


def test_local_without_speakers_skips_diarization(monkeypatch: pytest.MonkeyPatch) -> None:
    configs = run_settings(
        monkeypatch, {"transcription_type": "local", "transcription_diarization": False}
    )
    TranscriptionManager.transcribe("/shared/a.mp3")
    assert configs[0].pipeline == NO_DIARIZATION and configs[0].whisper == "small"


def test_plain_text_without_speakers_has_one_line_per_segment() -> None:
    lines = [Segment(0.0, 1.0, "One.", None), Segment(61.0, 62.0, "Two.", None)]
    assert to_plain_text(lines) == "[00:00:00] One.\n[00:01:01] Two."


FAKE_SCRIPT = """
import json, sys
sys.stderr.write("Transcribing a.mp3: 50%\\r")
if sys.argv[2] == "boom":
    sys.stderr.write("model crashed")
    sys.exit(3)
print(json.dumps({"language": sys.argv[3] or None, "duration": 1, "segments": [
    {"start": 0, "end": 1, "text": sys.argv[4] or "no speakers", "speaker": None}]}))
"""


@pytest.fixture
def fake_script(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """
    Replace the final pass script by a tiny one

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
        tmp_path (Path): temporary directory
    Returns:
        Path: script
    """
    script = tmp_path / "fake_process.py"
    script.write_text(FAKE_SCRIPT)
    monkeypatch.setattr(final_pass, "SCRIPT", script)
    monkeypatch.setattr(final_pass, "PYTHON_EXECUTABLE", sys.executable)
    return script


def test_final_pass_reads_stdout_and_relays_progress(
    fake_script: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    config = FinalPassConfig("small", "fr", NO_DIARIZATION, "")
    result = final_pass.run_final_pass(Path("a.mp3"), config)
    assert result.language == "fr" and result.segments[0].text == "no speakers"
    assert "Transcribing a.mp3: 50%" in capfd.readouterr().err


def test_final_pass_failure_reports_the_end_of_stderr(fake_script: Path) -> None:
    with pytest.raises(RuntimeError, match="code 3: .*model crashed"):
        final_pass.run_final_pass(Path("a.mp3"), FinalPassConfig("boom", "", "", ""))


def test_progress_bars_follow_segments_and_pyannote_steps(
    capfd: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    progress = ProgressFile(tmp_path / "progress.json")
    bar = meeting_process.TranscriptionBar("a.mp3", progress)
    bar(5.0, 10.0)
    bar(12.0, 10.0)
    bar.close()
    written = read_progress(tmp_path / "progress.json")
    assert written is not None and (written["stage"], written["fraction"]) == ("Transcribing", 1.0)
    hook = meeting_process.DiarizationBars("a.mp3", progress)
    hook("segmentation", None, total=4, completed=2)
    hook("segmentation", None, total=4, completed=4)
    hook("speaker_counting", None)
    hook.close()
    errors = capfd.readouterr().err
    assert "Transcribing a.mp3: 100%" in errors
    assert "Speakers a.mp3: segmentation: 100%" in errors
    assert "speaker_counting: 100%" in errors
    stage = read_progress(tmp_path / "progress.json")
    assert stage is not None and stage["stage"] == "Detecting speakers: counting speakers"
