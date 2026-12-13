"""Speed, duration and token use of one answer: generated tokens, streaming time and full time."""

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from tools.token_count import count_tokens

Clock = Callable[[], float]


@dataclass(frozen=True)
class AnswerTokens:
    """Tokens one answer used over its model rounds: prompt, and output split by kind."""

    input: int = 0
    thinking: int = 0
    actions: int = 0
    text: int = 0
    # Output total: the provider count when reported (at least the sum of the parts).
    output: int = 0

    def __add__(self, other: "AnswerTokens") -> "AnswerTokens":
        """
        Add the counts of another round

        Args:
            other (AnswerTokens): counts to add
        Returns:
            AnswerTokens: sums
        """
        return AnswerTokens(
            self.input + other.input,
            self.thinking + other.thinking,
            self.actions + other.actions,
            self.text + other.text,
            self.output + other.output,
        )


@dataclass(frozen=True)
class GenerationStats:
    """Tokens the model wrote, seconds it spent writing them, seconds the whole answer took, and token use."""

    output_tokens: int
    generation_seconds: float
    total_seconds: float
    tokens: AnswerTokens = AnswerTokens()


class GenerationMeter:
    """Time the model rounds of one answer (writing time starts at the first streamed chunk)."""

    def __init__(self, clock: Clock = time.monotonic) -> None:
        """
        Start the full-time clock

        Args:
            clock (Clock): monotonic clock in seconds
        Returns:
            None
        """
        self._clock = clock
        self._started = clock()
        self._lock = threading.Lock()
        self._tokens = 0
        self._usage = AnswerTokens()
        self._writing_seconds = 0.0
        self._round_start: float | None = None
        self._first_chunk: float | None = None

    def start_round(self) -> None:
        """
        Mark the start of a model call

        Returns:
            None
        """
        with self._lock:
            self._round_start = self._clock()
            self._first_chunk = None

    def chunk(self) -> None:
        """
        Mark a streamed chunk (the first one ends the prompt-reading delay)

        Returns:
            None
        """
        with self._lock:
            if self._first_chunk is None:
                self._first_chunk = self._clock()

    def end_round(self, text: str) -> None:
        """
        Count the text of a finished model call and its writing time

        Args:
            text (str): raw text the model wrote
        Returns:
            None
        """
        with self._lock:
            begin = self._first_chunk if self._first_chunk is not None else self._round_start
            if begin is not None:
                self._writing_seconds += self._clock() - begin
            self._tokens += count_tokens(text)
            self._round_start = None
            self._first_chunk = None

    def add_usage(self, usage: AnswerTokens) -> None:
        """
        Add the token use of a finished model call

        Args:
            usage (AnswerTokens): tokens the call used
        Returns:
            None
        """
        with self._lock:
            self._usage += usage

    def stats(self) -> GenerationStats:
        """
        Read the totals so far

        Returns:
            GenerationStats: tokens, writing time, full time and token use
        """
        with self._lock:
            return GenerationStats(self._tokens, self._writing_seconds, self._clock() - self._started, self._usage)


SECONDS_PER_MINUTE = 60
StatsColumns = dict[str, int | float | None]
# ChatMessage columns holding the stats of an answer.
STATS_COLUMN_NAMES = (
    "output_tokens",
    "generation_seconds",
    "total_seconds",
    "input_tokens",
    "thinking_tokens",
    "action_tokens",
    "text_tokens",
    "generated_tokens",
)


def stats_columns(stats: GenerationStats | None) -> StatsColumns:
    """
    Map the stats of an answer to its ChatMessage columns

    Args:
        stats (GenerationStats | None): stats, None for messages that are not answers
    Returns:
        StatsColumns: column values (all None without stats)
    """
    if stats is None:
        return dict.fromkeys(STATS_COLUMN_NAMES)
    tokens = stats.tokens
    return {
        "output_tokens": stats.output_tokens,
        "generation_seconds": stats.generation_seconds,
        "total_seconds": stats.total_seconds,
        "input_tokens": tokens.input,
        "thinking_tokens": tokens.thinking,
        "action_tokens": tokens.actions,
        "text_tokens": tokens.text,
        "generated_tokens": tokens.output,
    }


def budget_check(meter: GenerationMeter, token_budget: int, minutes: float) -> Callable[[], str | None]:
    """
    Build the check that stops an answer once its budget is spent

    Args:
        meter (GenerationMeter): meter of the answer
        token_budget (int): tokens the model may write, 0 for no limit
        minutes (float): minutes the answer may take, 0 for no limit
    Returns:
        Callable[[], str | None]: returns the note to add when the budget is spent, else None
    """

    def check() -> str | None:
        stats = meter.stats()
        if token_budget and stats.output_tokens >= token_budget:
            return f"_Stopped: the answer used its budget of {token_budget} written tokens._"
        if minutes and stats.total_seconds >= minutes * SECONDS_PER_MINUTE:
            return f"_Stopped: the answer used its time budget of {minutes:g} minutes._"
        return None

    return check
