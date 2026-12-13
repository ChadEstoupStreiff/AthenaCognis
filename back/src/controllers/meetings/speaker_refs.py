"""Speaker references in AI notes ({{SPEAKER_00}}) and speaker names guessed from the transcript."""

import json
import logging
import re
from dataclasses import dataclass
from typing import Callable, Dict, List, Mapping, Optional, Sequence

from controllers.meetings.transcript import (
    Segment,
    default_speaker_name,
    speaker_name,
    to_plain_text,
)

logger = logging.getLogger(__name__)

# {{SPEAKER_00}}: a speaker in the notes, shown with the name current at display time.
TOKEN = re.compile(r"\{\{(SPEAKER_\d+)\}\}")
TOKEN_FORMAT = "{{{{{label}}}}}"
# Mark of a guessed name until the user confirms it ("Ada?").
GUESS_MARK = "?"
CODE_FENCE = "```"
# Confidence levels kept from the guesses (low ones are dropped).
KEPT_CONFIDENCE = ("high", "medium")
MAX_GUESS_LENGTH = 80
MAX_EVIDENCE_LENGTH = 200

Ask = Callable[[str], str]


@dataclass(frozen=True)
class NameGuess:
    """Name of a speaker guessed from what was said."""

    name: str
    evidence: str

    def to_dict(self) -> Dict[str, str]:
        """
        Serialize for storage and the API

        Returns:
            Dict[str, str]: {name, evidence}
        """
        return {"name": self.name, "evidence": self.evidence}


def token(label: str) -> str:
    """
    Write the reference of a speaker

    Args:
        label (str): speaker label
    Returns:
        str: "{{SPEAKER_00}}"
    """
    return TOKEN_FORMAT.format(label=label)


def speaker_labels(segments: Sequence[Segment]) -> List[str]:
    """
    List the speakers of a transcript in order of first appearance

    Args:
        segments (Sequence[Segment]): transcript lines
    Returns:
        List[str]: labels
    """
    return list(dict.fromkeys(segment.speaker for segment in segments if segment.speaker))


def display_names(names: Mapping[str, str], guesses: Mapping[str, NameGuess]) -> Dict[str, str]:
    """
    Merge the names given by the user with the guessed ones ("Ada?"), the user's winning

    Args:
        names (Mapping[str, str]): names given by the user
        guesses (Mapping[str, NameGuess]): guessed names
    Returns:
        Dict[str, str]: name per label
    """
    merged = {label: f"{guess.name}{GUESS_MARK}" for label, guess in guesses.items()}
    merged.update({label: name for label, name in names.items() if name.strip()})
    return merged


def resolve_refs(text: str, names: Mapping[str, str]) -> str:
    """
    Replace the speaker references of a note with the current names

    Args:
        text (str): note with {{SPEAKER_00}} references
        names (Mapping[str, str]): name per label (display_names)
    Returns:
        str: note with names
    """
    return TOKEN.sub(lambda match: speaker_name(match.group(1), names), text)


def token_transcript(segments: Sequence[Segment]) -> str:
    """
    Write a transcript with speaker references in place of names

    Args:
        segments (Sequence[Segment]): transcript lines
    Returns:
        str: "[HH:MM:SS] {{SPEAKER_00}}: text" lines
    """
    return to_plain_text(segments, {label: token(label) for label in speaker_labels(segments)})


def speaker_legend(labels: Sequence[str], names: Mapping[str, str]) -> str:
    """
    List the speakers for the notes prompt, with the names already known

    Args:
        labels (Sequence[str]): speaker labels
        names (Mapping[str, str]): name per label (display_names)
    Returns:
        str: one "{{SPEAKER_00}} = Ada" line per speaker ("name unknown" when unnamed)
    """
    return "\n".join(
        f"{token(label)} = {names[label] if names.get(label) else 'name unknown'}" for label in labels
    )


def tokenize_names(text: str, labels: Sequence[str], names: Mapping[str, str]) -> str:
    """
    Turn the speaker names the AI wrote anyway ("Speaker 2", a known name) into references

    Args:
        text (str): AI note
        labels (Sequence[str]): speaker labels
        names (Mapping[str, str]): name per label (display_names)
    Returns:
        str: note with references
    """
    spoken: Dict[str, str] = {default_speaker_name(label): label for label in labels}
    spoken.update({names[label].rstrip(GUESS_MARK): label for label in labels if names.get(label)})
    for name in sorted(spoken, key=len, reverse=True):
        pattern = re.compile(rf"(?<![\w{{]){re.escape(name)}\??(?![\w}}])")
        text = pattern.sub(token(spoken[name]), text)
    return text


# MARK: Name guesses


def parse_guesses(raw: str, labels: Sequence[str]) -> Dict[str, NameGuess]:
    """
    Read the guesses of an AI answer: known labels, kept confidence, one speaker per name

    Args:
        raw (str): AI answer, a JSON array of {speaker, name, confidence, evidence}
        labels (Sequence[str]): speaker labels to name
    Returns:
        Dict[str, NameGuess]: guess per label
    """
    text = raw.strip().removeprefix(CODE_FENCE + "json").strip(CODE_FENCE).strip()
    first, last = text.find("["), text.rfind("]")
    try:
        items = json.loads(text[first : last + 1]) if 0 <= first < last else []
    except json.JSONDecodeError:
        logger.warning("Meetings >> speaker names: unreadable answer %r", raw[:200])
        return {}
    guesses: Dict[str, NameGuess] = {}
    for item in items if isinstance(items, list) else []:
        guess = guess_of(item, labels)
        if guess is not None and guess[0] not in guesses:
            guesses[guess[0]] = guess[1]
    return unique_names(guesses)


def guess_of(item: object, labels: Sequence[str]) -> Optional[tuple[str, NameGuess]]:
    """
    Read one guess of the AI answer

    Args:
        item (object): parsed JSON item
        labels (Sequence[str]): speaker labels to name
    Returns:
        Optional[tuple[str, NameGuess]]: (label, guess), None when unusable or unsure
    """
    if not isinstance(item, dict):
        return None
    label, name = str(item.get("speaker", "")).strip("{} "), str(item.get("name") or "").strip()
    if label not in labels or not name or str(item.get("confidence", "")).lower() not in KEPT_CONFIDENCE:
        return None
    if name.lower() == default_speaker_name(label).lower() or TOKEN.search(name):
        return None
    evidence = str(item.get("evidence") or "").strip()[:MAX_EVIDENCE_LENGTH]
    return label, NameGuess(name[:MAX_GUESS_LENGTH], evidence)


def unique_names(guesses: Mapping[str, NameGuess]) -> Dict[str, NameGuess]:
    """
    Drop the names guessed for several speakers (the AI could not tell them apart)

    Args:
        guesses (Mapping[str, NameGuess]): guess per label
    Returns:
        Dict[str, NameGuess]: guesses whose name is unique
    """
    counts: Dict[str, int] = {}
    for guess in guesses.values():
        counts[guess.name.lower()] = counts.get(guess.name.lower(), 0) + 1
    return {label: guess for label, guess in guesses.items() if counts[guess.name.lower()] == 1}


def guess_names(
    segments: Sequence[Segment], names: Mapping[str, str], ask: Callable[[List[str], str], str]
) -> Dict[str, NameGuess]:
    """
    Guess the names of the speakers the user did not name, from what was said

    Args:
        segments (Sequence[Segment]): transcript lines
        names (Mapping[str, str]): names given by the user (never guessed again, never reused)
        ask (Callable[[List[str], str], str]): (labels to name, transcript) → AI answer
    Returns:
        Dict[str, NameGuess]: guess per unnamed label
    """
    unnamed = [label for label in speaker_labels(segments) if not names.get(label, "").strip()]
    if not unnamed:
        return {}
    guesses = parse_guesses(ask(unnamed, token_transcript(segments)), unnamed)
    taken = {name.strip().lower() for name in names.values()}
    return {label: guess for label, guess in guesses.items() if guess.name.lower() not in taken}
