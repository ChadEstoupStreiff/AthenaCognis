"""Voice memory of meeting speakers: one voice vector per speaker, matched against known people."""

import json
import logging
from dataclasses import dataclass
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
from numpy.typing import NDArray

from controllers.meetings.audio_store import SAMPLE_RATE
from controllers.meetings.transcript import Turn

logger = logging.getLogger(__name__)

# Shorter turns give noisy vectors.
MIN_TURN_SECONDS = 1.5
# Longer turns are cut: enough voice, less compute.
MAX_CLIP_SECONDS = 10.0
# Longest clean turns embedded per speaker.
MAX_TURNS_PER_SPEAKER = 10
# Below this much clean speech a speaker gets no voice (too unreliable to match or learn).
MIN_VOICE_SECONDS = 5.0
# Cosine similarity from which a speaker is linked to the person.
MATCH_SURE = 0.75
# Cosine similarity from which the person is only suggested ("Ada?").
MATCH_MAYBE = 0.6
# Voice samples kept per person (oldest dropped).
MAX_PRINTS_PER_CONTACT = 20
# Decimals stored per vector value.
VECTOR_DECIMALS = 5
# Evidence of a guess coming from a voice match.
VOICE_EVIDENCE = "Voice match"

Vector = List[float]
Embed = Callable[[NDArray[np.float32]], NDArray[np.float64]]


@dataclass(frozen=True)
class VoiceMatch:
    """Best known person for a speaker's voice."""

    contact_id: str
    score: float


def overlaps(turn: Turn, others: Sequence[Turn]) -> bool:
    """
    Tell whether another speaker talks during a turn

    Args:
        turn (Turn): turn
        others (Sequence[Turn]): every turn
    Returns:
        bool: True when a turn of another speaker overlaps it
    """
    return any(
        other.speaker != turn.speaker and other.start < turn.end and turn.start < other.end
        for other in others
    )


def clean_turns(turns: Sequence[Turn]) -> List[Turn]:
    """
    Keep the turns long enough and spoken by one person alone

    Args:
        turns (Sequence[Turn]): speaker turns
    Returns:
        List[Turn]: clean turns, in input order
    """
    return [
        turn
        for turn in turns
        if turn.end - turn.start >= MIN_TURN_SECONDS and not overlaps(turn, turns)
    ]


def clip_seconds(turn: Turn) -> float:
    """
    Get the length of a turn once cut to MAX_CLIP_SECONDS

    Args:
        turn (Turn): turn
    Returns:
        float: seconds embedded
    """
    return min(turn.end - turn.start, MAX_CLIP_SECONDS)


def speaker_clips(turns: Sequence[Turn]) -> Dict[str, List[Turn]]:
    """
    Pick the longest clean turns of each speaker with enough speech

    Args:
        turns (Sequence[Turn]): speaker turns
    Returns:
        Dict[str, List[Turn]]: turns to embed per label (speakers with too little speech left out)
    """
    by_speaker: Dict[str, List[Turn]] = {}
    for turn in clean_turns(turns):
        by_speaker.setdefault(turn.speaker, []).append(turn)
    clips: Dict[str, List[Turn]] = {}
    for label, own in by_speaker.items():
        longest = sorted(own, key=lambda turn: turn.end - turn.start, reverse=True)[:MAX_TURNS_PER_SPEAKER]
        if sum(clip_seconds(turn) for turn in longest) >= MIN_VOICE_SECONDS:
            clips[label] = longest
    return clips


def normalized(vector: NDArray[np.float64]) -> NDArray[np.float64]:
    """
    Scale a vector to length 1

    Args:
        vector (NDArray[np.float64]): vector
    Returns:
        NDArray[np.float64]: unit vector (zeros stay zeros)
    """
    length = float(np.linalg.norm(vector))
    return vector / length if length > 0 else vector


def centroid(vectors: Sequence[NDArray[np.float64]]) -> Vector:
    """
    Average voice vectors into one unit vector

    Args:
        vectors (Sequence[NDArray[np.float64]]): vectors of one speaker
    Returns:
        Vector: rounded unit average
    """
    mean = np.mean([normalized(vector) for vector in vectors], axis=0)
    return [round(float(value), VECTOR_DECIMALS) for value in normalized(mean)]


def speaker_voices(audio: NDArray[np.float32], turns: Sequence[Turn], embed: Embed) -> Dict[str, Vector]:
    """
    Compute one voice vector per speaker from their clean turns

    Args:
        audio (NDArray[np.float32]): 16 kHz mono samples
        turns (Sequence[Turn]): speaker turns
        embed (Embed): samples → voice embedding
    Returns:
        Dict[str, Vector]: vector per label (speakers with too little speech left out)
    """
    voices: Dict[str, Vector] = {}
    for label, clips in speaker_clips(turns).items():
        vectors = [
            embed(audio[int(turn.start * SAMPLE_RATE) : int((turn.start + clip_seconds(turn)) * SAMPLE_RATE)])
            for turn in clips
        ]
        voices[label] = centroid(vectors)
    return voices


def similarity(first: Sequence[float], second: Sequence[float]) -> float:
    """
    Measure how alike two voices are

    Args:
        first (Sequence[float]): voice vector
        second (Sequence[float]): voice vector
    Returns:
        float: cosine similarity (0 when sizes differ or a vector is empty)
    """
    if len(first) != len(second) or not first:
        return 0.0
    left = normalized(np.asarray(first, dtype=np.float64))
    right = normalized(np.asarray(second, dtype=np.float64))
    return float(np.dot(left, right))


def ranked_pairs(
    voices: Mapping[str, Vector], prints: Mapping[str, Sequence[Vector]]
) -> List[Tuple[float, str, str]]:
    """
    Score every speaker against every person (their closest sample), best first

    Args:
        voices (Mapping[str, Vector]): vector per speaker label
        prints (Mapping[str, Sequence[Vector]]): samples per contact id
    Returns:
        List[Tuple[float, str, str]]: (score, label, contact id), from MATCH_MAYBE up
    """
    pairs = [
        (max(similarity(voice, sample) for sample in samples), label, contact_id)
        for label, voice in voices.items()
        for contact_id, samples in prints.items()
        if samples
    ]
    return sorted((pair for pair in pairs if pair[0] >= MATCH_MAYBE), reverse=True)


def assign(voices: Mapping[str, Vector], prints: Mapping[str, Sequence[Vector]]) -> Dict[str, VoiceMatch]:
    """
    Give speakers the people they sound like: best score first, one person per speaker and back

    Args:
        voices (Mapping[str, Vector]): vector per speaker label
        prints (Mapping[str, Sequence[Vector]]): samples per contact id
    Returns:
        Dict[str, VoiceMatch]: match per label (scores from MATCH_MAYBE up)
    """
    matches: Dict[str, VoiceMatch] = {}
    taken: set[str] = set()
    for score, label, contact_id in ranked_pairs(voices, prints):
        if label in matches or contact_id in taken:
            continue
        matches[label] = VoiceMatch(contact_id, round(score, 2))
        taken.add(contact_id)
    return matches


def load_vector(raw: object) -> Optional[Vector]:
    """
    Read a stored vector

    Args:
        raw (object): list of numbers
    Returns:
        Optional[Vector]: vector, None when not a list of numbers
    """
    if not isinstance(raw, list) or not raw:
        return None
    if not all(isinstance(value, (int, float)) for value in raw):
        return None
    return [float(value) for value in raw]


def load_voices(raw: Optional[str]) -> Dict[str, Vector]:
    """
    Read the stored voice vectors of a meeting

    Args:
        raw (Optional[str]): JSON {label: [floats]}
    Returns:
        Dict[str, Vector]: vector per label (empty when unset or unreadable)
    """
    try:
        data = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        logger.warning("Unreadable speaker voices")
        return {}
    if not isinstance(data, dict):
        return {}
    voices = {str(label): load_vector(vector) for label, vector in data.items()}
    return {label: vector for label, vector in voices.items() if vector is not None}


def load_scores(raw: Optional[str]) -> Dict[str, float]:
    """
    Read the stored voice match scores of a meeting

    Args:
        raw (Optional[str]): JSON {label: score}
    Returns:
        Dict[str, float]: score per label (empty when unset or unreadable)
    """
    try:
        data = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        logger.warning("Unreadable speaker matches: %s", raw)
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(label): float(score) for label, score in data.items() if isinstance(score, (int, float))}


def dump_json(data: Mapping[str, object]) -> Optional[str]:
    """
    Serialize a per-label map, None when empty

    Args:
        data (Mapping[str, object]): value per label
    Returns:
        Optional[str]: JSON, None when empty
    """
    return json.dumps(dict(data)) if data else None


def voice_evidence(score: float) -> str:
    """
    Explain a guess coming from a voice match

    Args:
        score (float): similarity
    Returns:
        str: "Voice match 0.68"
    """
    return f"{VOICE_EVIDENCE} {score:.2f}"


def is_voice_guess(evidence: str) -> bool:
    """
    Tell whether a guess comes from a voice match (it wins over the transcript guess)

    Args:
        evidence (str): guess evidence
    Returns:
        bool: True for a voice match
    """
    return evidence.startswith(VOICE_EVIDENCE)
