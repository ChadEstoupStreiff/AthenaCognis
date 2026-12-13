import io
from datetime import date
from pathlib import Path
from typing import Dict, List

import pytest
from conftest import SessionFactory

from controllers import MeetingNotesManager as notes_module
from controllers.MeetingNotesManager import MeetingNotesManager
from controllers.meetings import library, store
from controllers.meetings.notes import (
    NOTE_KINDS,
    prompt_for,
    selected_kinds,
    write_notes,
)
from controllers.meetings.progress import ProgressFile
from controllers.meetings.transcript import Segment


@pytest.fixture
def meeting_id(session_factory: SessionFactory, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> str:
    """
    Create a meeting with a named speaker and a final transcript

    Args:
        session_factory (SessionFactory): test database
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
        tmp_path (Path): temporary directory
    Returns:
        str: meeting id
    """
    monkeypatch.setattr(store, "MEETINGS_ROOT", tmp_path / ".meetings")
    monkeypatch.setattr(library, "LIBRARY_ROOT", tmp_path)
    meeting = store.create_upload("Budget review.mp3", io.BytesIO(b"x"))
    store.store_result(meeting, [Segment(0.0, 2.0, "We cut costs.", "SPEAKER_00")], "en", 2.0)
    store.rename_speakers(meeting, {"SPEAKER_00": "Ana"})
    return meeting


def use_settings(monkeypatch: pytest.MonkeyPatch, values: Dict[str, object]) -> None:
    """
    Set the settings read by the notes job

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
        values (Dict[str, object]): settings
    Returns:
        None
    """
    monkeypatch.setattr(notes_module, "get_setting", lambda key, default=None: values.get(key, default))


def test_known_kinds_are_kept_in_tab_order() -> None:
    kinds = selected_kinds(["todos", "nope", "summary"])
    assert [kind.key for kind in kinds] == ["summary", "todos"]
    assert selected_kinds(None) == []


def test_every_kind_has_a_prompt_with_the_transcript(meeting_id: str) -> None:
    meeting = store.get_meeting(meeting_id)
    for kind in NOTE_KINDS:
        prompt = prompt_for(kind, meeting, "[00:00:00] Ana: We cut costs.", 3600.0)
        assert "Budget review" in prompt and "Ana: We cut costs." in prompt
        assert not any(name in prompt for name in ("{title}", "{date}", "{transcript}", "{words}", "{duration}"))


def test_notes_are_written_one_by_one_with_speaker_references(meeting_id: str, tmp_path: Path) -> None:
    prompts: List[str] = []

    def ask(prompt: str) -> str:
        """
        Answer like a model

        Args:
            prompt (str): prompt
        Returns:
            str: answer
        """
        prompts.append(prompt)
        return f" answer {len(prompts)} "

    kinds = selected_kinds(["summary", "todos"])
    progress = ProgressFile(tmp_path / "p.json", plan=[kind.label for kind in kinds])
    assert write_notes(meeting_id, kinds, ask, progress, False) == 2
    assert "[00:00:00] {{SPEAKER_00}}: We cut costs." in prompts[0]
    assert "{{SPEAKER_00}} = Ana" in prompts[0]
    assert store.get_view(meeting_id).notes == {"summary": "answer 1", "todos": "answer 2"}


def test_saved_markdown_starts_with_the_notes(meeting_id: str, tmp_path: Path) -> None:
    store.save_note(meeting_id, "todos", "- [ ] **Ana**: send the budget")
    store.save_note(meeting_id, "summary", "Costs were cut.")
    request = library.SaveRequest("Budget", date(2026, 12, 10), "meetings", [], [])
    paths = library.save(meeting_id, request, lambda path: None, lambda path: None)
    text = Path(paths[1]).read_text()
    assert text.index("## Summary") < text.index("## To-dos") < text.index("## Transcript")
    assert "**Ana** `00:00:00`" in text


def test_final_pass_always_queues_notes_or_names(
    meeting_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_settings(monkeypatch, {"meeting_notes_auto": False, "meeting_notes_outputs": ["summary"]})
    MeetingNotesManager.after_final_pass(meeting_id)
    assert MeetingNotesManager.has_open_task(meeting_id)
    assert not MeetingNotesManager.request(meeting_id)


def test_no_selected_output_still_guesses_names(
    meeting_id: str, monkeypatch: pytest.MonkeyPatch, session_factory: SessionFactory
) -> None:
    use_settings(monkeypatch, {"meeting_notes_outputs": []})
    store.rename_speakers(meeting_id, {"SPEAKER_00": ""})
    answer = '[{"speaker": "SPEAKER_00", "name": "Ana", "confidence": "high", "evidence": "I am Ana"}]'
    monkeypatch.setattr(notes_module, "ask_notes_llm", lambda prompt: answer)
    with session_factory() as db:
        assert MeetingNotesManager.process(meeting_id, db) == "0 notes written, 1 speaker names guessed"
    assert store.get_view(meeting_id).speaker_guesses == {"SPEAKER_00": {"name": "Ana", "evidence": "I am Ana"}}


def test_notes_routing_falls_back_to_summaries(monkeypatch: pytest.MonkeyPatch) -> None:
    use_settings(monkeypatch, {})
    assert notes_module.routing_prefix() == "summarization"
    use_settings(monkeypatch, {"meeting_notes_type": "Claude"})
    assert notes_module.routing_prefix() == "meeting_notes"
