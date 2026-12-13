from typing import List

import numpy as np
from numpy.typing import NDArray

from controllers.meetings import voiceprints
from controllers.meetings.audio_store import SAMPLE_RATE
from controllers.meetings.final_pass import voices_from
from controllers.meetings.transcript import Turn
from controllers.meetings.voiceprints import (
    VoiceMatch,
    assign,
    clean_turns,
    speaker_clips,
)


def test_clean_turns_drop_short_and_overlapping() -> None:
    turns = [
        Turn(0.0, 3.0, "A"),
        Turn(2.5, 6.0, "B"),
        Turn(7.0, 8.0, "A"),
        Turn(9.0, 12.0, "A"),
    ]
    assert clean_turns(turns) == [Turn(9.0, 12.0, "A")]


def test_speaker_clips_need_enough_speech() -> None:
    turns = [Turn(0.0, 3.0, "A"), Turn(4.0, 7.0, "A"), Turn(8.0, 10.0, "B")]
    clips = speaker_clips(turns)
    assert list(clips) == ["A"]
    assert len(clips["A"]) == 2


def test_speaker_voices_embed_each_clip_and_average() -> None:
    audio = np.zeros(int(30 * SAMPLE_RATE), dtype=np.float32)
    lengths: List[int] = []

    def embed(samples: NDArray[np.float32]) -> NDArray[np.float64]:
        lengths.append(len(samples))
        return np.array([3.0, 4.0])

    voices = voiceprints.speaker_voices(audio, [Turn(0.0, 3.0, "A"), Turn(4.0, 20.0, "A")], embed)
    assert voices == {"A": [0.6, 0.8]}
    assert sorted(lengths) == [3 * SAMPLE_RATE, int(voiceprints.MAX_CLIP_SECONDS * SAMPLE_RATE)]


def test_assign_best_first_one_person_each() -> None:
    voices = {"S0": [1.0, 0.0], "S1": [0.9, 0.1]}
    prints = {"ada": [[1.0, 0.0]], "bob": [[0.0, 1.0], [0.8, 0.6]]}
    matches = assign(voices, prints)
    assert matches["S0"] == VoiceMatch("ada", 1.0)
    assert matches["S1"].contact_id == "bob"


def test_assign_skips_low_scores() -> None:
    assert assign({"S0": [1.0, 0.0]}, {"ada": [[0.0, 1.0]]}) == {}


def test_similarity_of_mismatched_sizes_is_zero() -> None:
    assert voiceprints.similarity([1.0], [1.0, 0.0]) == 0.0


def test_load_voices_drop_bad_entries() -> None:
    assert voiceprints.load_voices('{"A": [1, 2], "B": "x", "C": []}') == {"A": [1.0, 2.0]}
    assert voiceprints.load_voices("nope") == {}
    assert voices_from({"A": [0.5], "B": None}) == {"A": [0.5]}


def test_voice_guess_evidence() -> None:
    evidence = voiceprints.voice_evidence(0.684)
    assert evidence == "Voice match 0.68"
    assert voiceprints.is_voice_guess(evidence)
    assert not voiceprints.is_voice_guess("Said 'I am Ada'")
