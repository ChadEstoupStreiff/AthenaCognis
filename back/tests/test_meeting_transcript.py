from datetime import datetime
from typing import List

import numpy as np

from controllers.meetings.speakers import OnlineSpeakers
from controllers.meetings.transcript import (
    LiveAgreement,
    Segment,
    Turn,
    Word,
    build_segments,
    format_timestamp,
    speaker_name,
    to_markdown,
)


def words(*items: tuple[float, float, str]) -> List[Word]:
    """
    Build words from (start, end, text) tuples

    Args:
        *items (tuple[float, float, str]): words
    Returns:
        List[Word]: words
    """
    return [Word(start, end, text) for start, end, text in items]


def test_word_is_confirmed_only_when_two_passes_agree() -> None:
    agreement = LiveAgreement()
    first = agreement.update(words((0.0, 0.4, " Hello"), (0.5, 0.9, " word")))
    assert first == [] and agreement.open_words == []
    agreement.update(words((0.0, 0.4, " hello"), (0.5, 0.9, " world"), (1.0, 1.3, " again")))
    assert [word.text for word in agreement.open_words] == [" hello"]
    assert [word.text for word in agreement.hypothesis] == [" world", " again"]


def test_sentence_end_closes_a_segment_and_moves_the_buffer() -> None:
    agreement = LiveAgreement()
    passage = words((0.0, 0.4, " Good"), (0.5, 1.0, " morning."), (1.5, 1.9, " Next"))
    agreement.update(passage)
    closed = agreement.update(passage)
    assert [[word.text for word in segment] for segment in closed] == [[" Good", " morning."]]
    assert agreement.buffer_start == 1.0
    assert [word.text for word in agreement.open_words] == [" Next"]


def test_words_already_committed_are_not_committed_twice() -> None:
    agreement = LiveAgreement()
    passage = words((0.0, 0.4, " One"), (0.5, 0.9, " two"))
    agreement.update(passage)
    agreement.update(passage)
    agreement.update(passage + words((1.0, 1.4, " three")))
    assert [word.text for word in agreement.open_words] == [" One", " two"]


def test_long_pause_closes_a_segment() -> None:
    agreement = LiveAgreement()
    passage = words((0.0, 0.4, " Yes"), (2.0, 2.4, " so"), (2.5, 2.9, " then"))
    agreement.update(passage)
    closed = agreement.update(passage)
    assert [[word.text for word in segment] for segment in closed] == [[" Yes"]]


def test_flush_returns_every_pending_word() -> None:
    agreement = LiveAgreement()
    agreement.update(words((0.0, 0.4, " a"), (0.5, 0.9, " b")))
    agreement.update(words((0.0, 0.4, " a"), (0.5, 0.9, " c")))
    assert [word.text for word in agreement.flush()] == [" a", " c"]
    assert agreement.open_words == [] and agreement.hypothesis == []


def test_words_take_the_speaker_of_their_turn_and_group_by_speaker() -> None:
    spoken = words((0.0, 0.5, " Hi"), (0.6, 1.0, " there."), (1.2, 1.6, " Hello"), (1.7, 2.0, " back."))
    turns = [Turn(0.0, 1.1, "SPEAKER_00"), Turn(1.1, 2.5, "SPEAKER_01")]
    assert build_segments(spoken, turns) == [
        Segment(0.0, 1.0, "Hi there.", "SPEAKER_00"),
        Segment(1.2, 2.0, "Hello back.", "SPEAKER_01"),
    ]


def test_word_outside_every_turn_takes_the_nearest_speaker() -> None:
    spoken = words((5.0, 5.5, " late"))
    turns = [Turn(0.0, 1.0, "SPEAKER_00"), Turn(4.0, 4.8, "SPEAKER_01")]
    assert build_segments(spoken, turns)[0].speaker == "SPEAKER_01"


def test_without_diarization_segments_have_no_speaker() -> None:
    segments = build_segments(words((0.0, 0.5, " solo")), [])
    assert segments == [Segment(0.0, 0.5, "solo", None)]


def test_speaker_names_fall_back_to_numbered_defaults() -> None:
    assert speaker_name("SPEAKER_00", {}) == "Speaker 1"
    assert speaker_name("SPEAKER_01", {"SPEAKER_01": " Alice "}) == "Alice"
    assert speaker_name(None, {}) == "Unknown speaker"


def test_markdown_merges_consecutive_lines_of_a_speaker() -> None:
    segments = [
        Segment(0.0, 1.0, "Hi.", "SPEAKER_00"),
        Segment(1.0, 2.0, "Welcome.", "SPEAKER_00"),
        Segment(3725.0, 3726.0, "Thanks.", "SPEAKER_01"),
    ]
    text = to_markdown("Weekly", datetime(2026, 12, 10, 9, 30), segments, {"SPEAKER_01": "Bob"})
    assert text.splitlines() == [
        "# Weekly",
        "",
        "*2026-12-10 09:30 · 01:02:06*",
        "",
        "**Speaker 1** `00:00:00`",
        "Hi. Welcome.",
        "",
        "**Bob** `01:02:05`",
        "Thanks.",
    ]


def test_timestamp_format() -> None:
    assert format_timestamp(59.9) == "00:00:59"
    assert format_timestamp(3661) == "01:01:01"


def test_close_voices_join_one_speaker_and_far_voices_open_another() -> None:
    speakers = OnlineSpeakers(threshold=0.5)
    assert speakers.assign(np.array([1.0, 0.0, 0.0])) == "SPEAKER_00"
    assert speakers.assign(np.array([0.9, 0.1, 0.0])) == "SPEAKER_00"
    assert speakers.assign(np.array([0.0, 1.0, 0.0])) == "SPEAKER_01"
    assert speakers.counts == [2, 1]


def test_speaker_numbers_continue_after_a_restart() -> None:
    speakers = OnlineSpeakers(first_index=3)
    assert speakers.assign(np.array([1.0, 2.0])) == "SPEAKER_03"


def test_empty_embedding_gives_no_speaker() -> None:
    assert OnlineSpeakers().assign(np.zeros(4)) is None
