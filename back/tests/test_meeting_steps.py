import io
from pathlib import Path

import pytest
from conftest import SessionFactory

from controllers import MeetingManager as manager_module
from controllers.MeetingManager import MeetingManager
from controllers.MeetingNotesManager import MeetingNotesManager
from controllers.meetings import store
from controllers.meetings.final_pass import SPEAKERS_ONLY, FinalPassConfig, FinalResult
from controllers.meetings.notes import selected_kinds, summary_words, write_notes
from controllers.meetings.progress import ProgressFile
from controllers.meetings.steps import (
    MODE_FULL,
    MODE_SPEAKERS,
    StepPlan,
    StepsError,
    plan_steps,
)
from controllers.meetings.transcript import Segment, Turn, reassign_speakers

SELECTED = ["summary", "todos"]


@pytest.fixture
def meeting_id(session_factory: SessionFactory, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> str:
    """
    Create a meeting with a two-line transcript

    Args:
        session_factory (SessionFactory): test database
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
        tmp_path (Path): temporary directory
    Returns:
        str: meeting id
    """
    monkeypatch.setattr(store, "MEETINGS_ROOT", tmp_path)
    meeting = store.create_upload("call.mp3", io.BytesIO(b"x"))
    lines = [Segment(0.0, 2.0, "Hi.", "SPEAKER_00"), Segment(2.0, 4.0, "Hello.", "SPEAKER_00")]
    store.store_result(meeting, lines, "en", 4.0)
    return meeting


def test_no_steps_means_everything() -> None:
    assert plan_steps(None, SELECTED) == StepPlan(MODE_FULL, None)


@pytest.mark.parametrize(
    ("steps", "plan"),
    [
        (["speakers"], StepPlan(MODE_SPEAKERS, [])),
        (["transcription", "speakers"], StepPlan(MODE_FULL, [])),
        (["notes"], StepPlan(None, ["summary", "todos"])),
        (["notes:decisions", "notes:summary"], StepPlan(None, ["summary", "decisions"])),
        (["speakers", "notes:todos"], StepPlan(MODE_SPEAKERS, ["todos"])),
        (["names"], StepPlan(None, [])),
    ],
)
def test_steps_become_a_plan(steps: list[str], plan: StepPlan) -> None:
    assert plan_steps(steps, SELECTED) == plan


@pytest.mark.parametrize("steps", [["dance"], ["notes:poem"], ["notes"]])
def test_bad_or_empty_plans_are_refused(steps: list[str]) -> None:
    with pytest.raises(StepsError):
        plan_steps(steps, [])


def test_new_speakers_keep_the_text() -> None:
    lines = [Segment(0.0, 2.0, "Hi.", "SPEAKER_00"), Segment(2.0, 4.0, "Hello.", "SPEAKER_00")]
    turns = [Turn(0.0, 2.1, "SPEAKER_00"), Turn(2.1, 4.0, "SPEAKER_01")]
    assert reassign_speakers(lines, turns) == [
        Segment(0.0, 2.0, "Hi.", "SPEAKER_00"),
        Segment(2.0, 4.0, "Hello.", "SPEAKER_01"),
    ]


def test_speakers_only_pass_keeps_the_transcript_and_writes_chosen_notes(
    meeting_id: str, monkeypatch: pytest.MonkeyPatch, session_factory: SessionFactory
) -> None:
    configs: list[FinalPassConfig] = []

    def run(audio: Path, config: FinalPassConfig, progress: Path) -> FinalResult:
        """
        Answer like the script in speakers-only mode

        Args:
            audio (Path): audio
            config (FinalPassConfig): models
            progress (Path): progress file
        Returns:
            FinalResult: turns only
        """
        configs.append(config)
        return FinalResult(None, 4.0, [], [], [Turn(0.0, 2.1, "SPEAKER_00"), Turn(2.1, 4.0, "SPEAKER_01")])

    monkeypatch.setattr(manager_module, "run_final_pass", run)
    MeetingManager.request_pass(meeting_id, MODE_SPEAKERS, ["todos"])
    with session_factory() as db:
        MeetingManager.claim(meeting_id)
        MeetingManager.process(meeting_id, db)
    assert configs[0].whisper == SPEAKERS_ONLY
    view = store.get_view(meeting_id)
    assert [line["speaker"] for line in view.segments] == ["SPEAKER_00", "SPEAKER_01"]
    assert view.language == "en" and view.status == store.STATUS_READY
    assert MeetingNotesManager.has_open_task(meeting_id)


def test_rewriting_some_notes_keeps_the_others(meeting_id: str, tmp_path: Path) -> None:
    store.save_note(meeting_id, "summary", "old summary")
    store.save_note(meeting_id, "todos", "old todos")
    progress = ProgressFile(tmp_path / "p.json")
    write_notes(meeting_id, selected_kinds(["todos"]), lambda prompt: "new todos", progress, True)
    assert store.get_view(meeting_id).notes == {"summary": "old summary", "todos": "new todos"}


def test_summary_grows_with_the_meeting() -> None:
    assert summary_words(5 * 60) == 300
    assert summary_words(60 * 60) == 1400
    assert summary_words(3 * 3600) == 1500
