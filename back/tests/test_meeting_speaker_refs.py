import io
from pathlib import Path
from typing import List

import pytest
from conftest import SessionFactory

from controllers.meetings import store
from controllers.meetings.speaker_refs import (
    NameGuess,
    display_names,
    guess_names,
    parse_guesses,
    resolve_refs,
    speaker_legend,
    token_transcript,
    tokenize_names,
)
from controllers.meetings.transcript import Segment

LINES = [
    Segment(0.0, 2.0, "Hi, I'm Ada.", "SPEAKER_00"),
    Segment(2.0, 4.0, "Thanks Ada.", "SPEAKER_01"),
    Segment(4.0, 6.0, "Bye.", "SPEAKER_02"),
]
LABELS = ["SPEAKER_00", "SPEAKER_01", "SPEAKER_02"]


def test_transcript_and_legend_use_references() -> None:
    assert token_transcript(LINES[:1]) == "[00:00:00] {{SPEAKER_00}}: Hi, I'm Ada."
    legend = speaker_legend(LABELS[:2], {"SPEAKER_00": "Ada"})
    assert legend == "{{SPEAKER_00}} = Ada\n{{SPEAKER_01}} = name unknown"


def test_user_names_win_over_guesses_marked_with_a_question_mark() -> None:
    guesses = {"SPEAKER_00": NameGuess("Ada", ""), "SPEAKER_01": NameGuess("Bob", "")}
    assert display_names({"SPEAKER_01": "Robert"}, guesses) == {"SPEAKER_00": "Ada?", "SPEAKER_01": "Robert"}


def test_references_resolve_to_current_names_or_defaults() -> None:
    text = "{{SPEAKER_00}} asks {{SPEAKER_01}}; {{SPEAKER_09}} too."
    assert resolve_refs(text, {"SPEAKER_00": "Ada?"}) == "Ada? asks Speaker 2; Speaker 10 too."


def test_names_written_anyway_become_references() -> None:
    text = "Ada and Speaker 2 agree with Speaker 3, Adam disagrees, {{SPEAKER_00}} stays."
    result = tokenize_names(text, LABELS, {"SPEAKER_00": "Ada?"})
    assert result == "{{SPEAKER_00}} and {{SPEAKER_01}} agree with {{SPEAKER_02}}, Adam disagrees, {{SPEAKER_00}} stays."


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ('```json\n[{"speaker": "{{SPEAKER_00}}", "name": "Ada", "confidence": "high", "evidence": "I\'m Ada"}]\n```',
         {"SPEAKER_00": NameGuess("Ada", "I'm Ada")}),
        ('[{"speaker": "SPEAKER_00", "name": "Ada", "confidence": "low"}]', {}),
        (
            (
                '[{"speaker": "SPEAKER_00", "name": "Ada", "confidence": "high"},'
                ' {"speaker": "SPEAKER_01", "name": "ada", "confidence": "medium"}]'
            ),
            {},
        ),
        ('[{"speaker": "SPEAKER_07", "name": "Zed", "confidence": "high"}]', {}),
        ('[{"speaker": "SPEAKER_01", "name": "Speaker 2", "confidence": "high"}]', {}),
        ("not json", {}),
    ],
)
def test_only_sure_unique_guesses_of_known_speakers_are_kept(answer: str, expected: dict) -> None:
    assert parse_guesses(answer, LABELS) == expected


def test_guessing_skips_named_speakers_and_their_names() -> None:
    asked: List[List[str]] = []

    def ask(unnamed: List[str], transcript: str) -> str:
        """
        Answer like a model

        Args:
            unnamed (List[str]): labels to name
            transcript (str): transcript with references
        Returns:
            str: answer
        """
        asked.append(unnamed)
        return (
            '[{"speaker": "SPEAKER_00", "name": "Ada", "confidence": "high"},'
            ' {"speaker": "SPEAKER_02", "name": "Bob", "confidence": "high"}]'
        )

    assert guess_names(LINES, {"SPEAKER_01": "Bob"}, ask) == {"SPEAKER_00": NameGuess("Ada", "")}
    assert asked == [["SPEAKER_00", "SPEAKER_02"]]
    assert guess_names(LINES, dict.fromkeys(LABELS, "x"), ask) == {}


def test_store_resolves_notes_and_confirming_a_guess_drops_it(
    session_factory: SessionFactory, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(store, "MEETINGS_ROOT", tmp_path)
    meeting_id = store.create_upload("call.mp3", io.BytesIO(b"x"))
    store.store_result(meeting_id, LINES, "en", 6.0)
    store.save_note(meeting_id, "summary", "{{SPEAKER_00}} greets Speaker 2.")
    store.save_guesses(meeting_id, {"SPEAKER_00": NameGuess("Ada", "I'm Ada")})
    assert store.get_view(meeting_id).notes == {"summary": "{{SPEAKER_00}} greets {{SPEAKER_01}}."}
    assert store.resolved_notes(store.get_meeting(meeting_id)) == {"summary": "Ada? greets Speaker 2."}
    store.rename_speakers(meeting_id, {"SPEAKER_00": "Ada", "SPEAKER_01": "Bob"})
    assert store.get_view(meeting_id).speaker_guesses == {}
    assert store.resolved_notes(store.get_meeting(meeting_id)) == {"summary": "Ada greets Bob."}
