"""Transcript data and pure text logic: live word agreement, speaker alignment, Markdown."""

import re
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

SENTENCE_END = re.compile(r"[.!?…]['\")\]]*$")
NOT_WORD = re.compile(r"[^\w]+")
# A live segment closes at a sentence end, after a long pause, or once too long.
LIVE_PAUSE_SECONDS = 1.0
LIVE_MAX_SEGMENT_SECONDS = 15.0
# A final segment closes when the speaker changes, after a long pause, or at the
# first sentence end once too long.
FINAL_PAUSE_SECONDS = 1.5
FINAL_MAX_SEGMENT_SECONDS = 30.0
SECONDS_PER_HOUR = 3600
SECONDS_PER_MINUTE = 60
SPEAKER_LABEL = re.compile(r"^SPEAKER_(\d+)$")


@dataclass(frozen=True)
class Word:
    """Transcribed word with absolute times in seconds."""

    start: float
    end: float
    text: str


@dataclass(frozen=True)
class Turn:
    """Speaker turn found by diarization."""

    start: float
    end: float
    speaker: str


@dataclass(frozen=True)
class Segment:
    """Transcript line: one speaker, consecutive words."""

    start: float
    end: float
    text: str
    speaker: Optional[str] = None

    def to_dict(self) -> Dict[str, object]:
        """
        Convert to a JSON-ready dict

        Returns:
            Dict[str, object]: start, end, text, speaker
        """
        return asdict(self)


def segment_from_dict(data: object) -> Segment:
    """
    Read a stored segment

    Args:
        data (object): {start, end, text, speaker}
    Returns:
        Segment: segment
    Raises:
        TypeError: when a field has the wrong type
    """
    if not isinstance(data, Mapping):
        raise TypeError(f"Bad segment: {data!r}")
    start, end, text = data.get("start"), data.get("end"), data.get("text")
    speaker = data.get("speaker")
    if not isinstance(start, (int, float)) or not isinstance(end, (int, float)):
        raise TypeError(f"Bad segment times: {data}")
    if not isinstance(text, str) or not (speaker is None or isinstance(speaker, str)):
        raise TypeError(f"Bad segment text or speaker: {data}")
    return Segment(float(start), float(end), text, speaker)


def turn_from_dict(data: object) -> Turn:
    """
    Read a speaker turn printed by the final pass

    Args:
        data (object): {start, end, speaker}
    Returns:
        Turn: turn
    Raises:
        TypeError: when a field has the wrong type
    """
    if not isinstance(data, Mapping):
        raise TypeError(f"Bad turn: {data!r}")
    start, end, speaker = data.get("start"), data.get("end"), data.get("speaker")
    if not isinstance(start, (int, float)) or not isinstance(end, (int, float)):
        raise TypeError(f"Bad turn times: {data}")
    return Turn(float(start), float(end), str(speaker))


def reassign_speakers(segments: Sequence[Segment], turns: Sequence[Turn]) -> List[Segment]:
    """
    Keep the transcript lines and give each the speaker who talks most during it

    Args:
        segments (Sequence[Segment]): transcript lines
        turns (Sequence[Turn]): new speaker turns
    Returns:
        List[Segment]: same lines, new speakers
    """
    return [
        Segment(
            segment.start,
            segment.end,
            segment.text,
            speaker_of(Word(segment.start, segment.end, segment.text), turns),
        )
        for segment in segments
    ]


def normalize(text: str) -> str:
    """
    Fold a word for comparison (case and punctuation ignored)

    Args:
        text (str): word
    Returns:
        str: folded word
    """
    return NOT_WORD.sub("", text.lower())


def join_words(words: Iterable[Word]) -> str:
    """
    Join words into text (Whisper words carry their leading space)

    Args:
        words (Iterable[Word]): words
    Returns:
        str: text
    """
    return "".join(word.text for word in words).strip()


def agreed_count(previous: Sequence[Word], current: Sequence[Word]) -> int:
    """
    Count the leading words two successive hypotheses agree on

    Args:
        previous (Sequence[Word]): previous hypothesis
        current (Sequence[Word]): new hypothesis
    Returns:
        int: length of the common prefix
    """
    count = 0
    for before, now in zip(previous, current):
        if normalize(before.text) != normalize(now.text):
            break
        count += 1
    return count


def closes_segment(words: Sequence[Word], next_word: Optional[Word]) -> bool:
    """
    Tell whether a live segment ends after its last word

    Args:
        words (Sequence[Word]): words of the open segment, not empty
        next_word (Optional[Word]): following word, None when unknown yet
    Returns:
        bool: True at a sentence end, a long pause or a too long segment
    """
    last = words[-1]
    if SENTENCE_END.search(last.text.strip()):
        return True
    if last.end - words[0].start >= LIVE_MAX_SEGMENT_SECONDS:
        return True
    return next_word is not None and next_word.start - last.end >= LIVE_PAUSE_SECONDS


@dataclass
class LiveAgreement:
    """
    Local agreement of successive Whisper passes over a growing audio buffer

    A word is confirmed once two passes in a row agree on it; confirmed words are cut into
    segments, and the buffer restarts after the last closed segment.
    """

    buffer_start: float = 0.0
    open_words: List[Word] = field(default_factory=list)
    hypothesis: List[Word] = field(default_factory=list)

    @property
    def committed_end(self) -> float:
        """
        Get the end of the last confirmed word

        Returns:
            float: seconds
        """
        return self.open_words[-1].end if self.open_words else self.buffer_start

    def update(self, words: Sequence[Word]) -> List[List[Word]]:
        """
        Confirm the words this pass agrees on and close the finished segments

        Args:
            words (Sequence[Word]): new pass over the buffer, absolute times
        Returns:
            List[List[Word]]: words of each closed segment, oldest first
        """
        fresh = [word for word in words if (word.start + word.end) / 2 > self.committed_end]
        agreed = agreed_count(self.hypothesis, fresh)
        self.open_words.extend(fresh[:agreed])
        self.hypothesis = fresh[agreed:]
        return self.close_segments()

    def close_segments(self) -> List[List[Word]]:
        """
        Cut the confirmed words into finished segments

        Returns:
            List[List[Word]]: closed segments
        """
        closed: List[List[Word]] = []
        start = 0
        upcoming = self.open_words[1:] + self.hypothesis[:1]
        for index in range(len(self.open_words)):
            following = upcoming[index] if index < len(upcoming) else None
            if closes_segment(self.open_words[start : index + 1], following):
                closed.append(self.open_words[start : index + 1])
                start = index + 1
        if closed:
            self.buffer_start = closed[-1][-1].end
            self.open_words = self.open_words[start:]
        return closed

    def flush(self) -> List[Word]:
        """
        Take every pending word, confirmed or not (end of recording)

        Returns:
            List[Word]: open and hypothesis words
        """
        words = self.open_words + self.hypothesis
        if words:
            self.buffer_start = words[-1].end
        self.open_words, self.hypothesis = [], []
        return words

    def skip_to(self, seconds: float) -> None:
        """
        Drop a silent buffer start (nothing heard and nothing pending)

        Args:
            seconds (float): new buffer start
        Returns:
            None
        """
        if not self.open_words and not self.hypothesis:
            self.buffer_start = max(self.buffer_start, seconds)


def overlap(word: Word, turn: Turn) -> float:
    """
    Measure how long a word and a speaker turn overlap

    Args:
        word (Word): word
        turn (Turn): turn
    Returns:
        float: seconds of overlap, 0 when disjoint
    """
    return max(0.0, min(word.end, turn.end) - max(word.start, turn.start))


def distance(word: Word, turn: Turn) -> float:
    """
    Measure the gap between a word and a speaker turn

    Args:
        word (Word): word
        turn (Turn): turn
    Returns:
        float: seconds between them, 0 when they touch
    """
    return max(turn.start - word.end, word.start - turn.end, 0.0)


def speaker_of(word: Word, turns: Sequence[Turn]) -> Optional[str]:
    """
    Pick the speaker of a word: longest overlapping turn, else nearest turn

    Args:
        word (Word): word
        turns (Sequence[Turn]): diarization turns
    Returns:
        Optional[str]: speaker label, None without turns
    """
    if not turns:
        return None
    best = max(turns, key=lambda turn: overlap(word, turn))
    if overlap(word, best) > 0:
        return best.speaker
    return min(turns, key=lambda turn: distance(word, turn)).speaker


def continues(segment: List[Word], speaker: Optional[str], current: Optional[str], word: Word) -> bool:
    """
    Tell whether a word extends the open final segment

    Args:
        segment (List[Word]): open segment words, not empty
        speaker (Optional[str]): speaker of the word
        current (Optional[str]): speaker of the open segment
        word (Word): word
    Returns:
        bool: True to append, False to start a new segment
    """
    if speaker != current or word.start - segment[-1].end >= FINAL_PAUSE_SECONDS:
        return False
    too_long = segment[-1].end - segment[0].start >= FINAL_MAX_SEGMENT_SECONDS
    return not (too_long and SENTENCE_END.search(segment[-1].text.strip()))


def to_segment(words: Sequence[Word], speaker: Optional[str]) -> Segment:
    """
    Build a segment from its words

    Args:
        words (Sequence[Word]): words, not empty
        speaker (Optional[str]): speaker label
    Returns:
        Segment: segment
    """
    return Segment(words[0].start, words[-1].end, join_words(words), speaker)


def build_segments(words: Sequence[Word], turns: Sequence[Turn]) -> List[Segment]:
    """
    Give each word its speaker and group consecutive words into transcript lines

    Args:
        words (Sequence[Word]): transcribed words in time order
        turns (Sequence[Turn]): diarization turns
    Returns:
        List[Segment]: transcript lines
    """
    segments: List[Segment] = []
    open_words: List[Word] = []
    current: Optional[str] = None
    for word in words:
        speaker = speaker_of(word, turns)
        if open_words and continues(open_words, speaker, current, word):
            open_words.append(word)
            continue
        if open_words:
            segments.append(to_segment(open_words, current))
        open_words, current = [word], speaker
    if open_words:
        segments.append(to_segment(open_words, current))
    return segments


def default_speaker_name(label: str) -> str:
    """
    Turn a diarization label into a readable name ("SPEAKER_00" → "Speaker 1")

    Args:
        label (str): speaker label
    Returns:
        str: display name
    """
    match = SPEAKER_LABEL.match(label)
    return f"Speaker {int(match.group(1)) + 1}" if match else label


def speaker_name(label: Optional[str], names: Mapping[str, str]) -> str:
    """
    Get the display name of a speaker

    Args:
        label (Optional[str]): speaker label, None when unknown
        names (Mapping[str, str]): names given by the user
    Returns:
        str: display name
    """
    if label is None:
        return "Unknown speaker"
    return names.get(label, "").strip() or default_speaker_name(label)


def format_timestamp(seconds: float) -> str:
    """
    Format a position as HH:MM:SS

    Args:
        seconds (float): position
    Returns:
        str: timestamp
    """
    total = int(seconds)
    hours, rest = divmod(total, SECONDS_PER_HOUR)
    minutes, secs = divmod(rest, SECONDS_PER_MINUTE)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def merge_runs(segments: Sequence[Segment]) -> List[Tuple[Optional[str], float, List[str]]]:
    """
    Merge consecutive segments of the same speaker

    Args:
        segments (Sequence[Segment]): transcript lines
    Returns:
        List[Tuple[Optional[str], float, List[str]]]: (speaker, start, texts) per run
    """
    runs: List[Tuple[Optional[str], float, List[str]]] = []
    for segment in segments:
        if runs and runs[-1][0] == segment.speaker:
            runs[-1][2].append(segment.text)
        else:
            runs.append((segment.speaker, segment.start, [segment.text]))
    return runs


def to_markdown(
    title: str,
    day: datetime,
    segments: Sequence[Segment],
    names: Mapping[str, str],
    sections: Sequence[Tuple[str, str]] = (),
) -> str:
    """
    Write a transcript as Markdown with speaker names and timestamps, after the AI notes

    Args:
        title (str): meeting title
        day (datetime): meeting date
        segments (Sequence[Segment]): transcript lines
        names (Mapping[str, str]): speaker names given by the user
        sections (Sequence[Tuple[str, str]]): (heading, markdown) of each AI note
    Returns:
        str: Markdown document
    """
    duration = format_timestamp(segments[-1].end) if segments else format_timestamp(0)
    lines = [f"# {title}", "", f"*{day:%Y-%m-%d %H:%M} · {duration}*", ""]
    for heading, text in sections:
        lines.extend([f"## {heading}", "", text.strip(), ""])
    if sections:
        lines.extend(["## Transcript", ""])
    for speaker, start, texts in merge_runs(segments):
        name = speaker_name(speaker, names)
        lines.extend([f"**{name}** `{format_timestamp(start)}`", " ".join(texts), ""])
    return "\n".join(lines)


def to_plain_text(segments: Sequence[Segment], names: Optional[Mapping[str, str]] = None) -> str:
    """
    Write a transcript as text lines: "[HH:MM:SS] Speaker N: text", no names without speakers

    Args:
        segments (Sequence[Segment]): transcript lines
        names (Optional[Mapping[str, str]]): speaker names given by the user
    Returns:
        str: transcript
    """
    if not any(segment.speaker for segment in segments):
        return "\n".join(f"[{format_timestamp(segment.start)}] {segment.text}" for segment in segments)
    return "\n".join(
        f"[{format_timestamp(start)}] {speaker_name(speaker, names or {})}: {' '.join(texts)}"
        for speaker, start, texts in merge_runs(segments)
    )
