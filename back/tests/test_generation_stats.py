"""Speed and duration of an answer."""

from controllers.assistant.generation_stats import (
    AnswerTokens,
    GenerationMeter,
    GenerationStats,
    stats_columns,
)
from controllers.assistant.model_call import round_tokens
from tools.chat_turn import ChatTurn, NativeCall


class FakeClock:
    """Clock moved by hand."""

    def __init__(self) -> None:
        """
        Start at zero

        Returns:
            None
        """
        self.now = 0.0

    def __call__(self) -> float:
        """
        Read the time

        Returns:
            float: seconds
        """
        return self.now


def test_writing_time_starts_at_first_chunk_and_sums_rounds() -> None:
    """
    Skip the prompt-reading delay, add up rounds, and keep tool time in the full time only
    """
    clock = FakeClock()
    meter = GenerationMeter(clock)
    meter.start_round()
    clock.now = 2.0
    meter.chunk()
    clock.now = 3.0
    meter.chunk()
    clock.now = 4.0
    meter.end_round("hello world")
    clock.now = 10.0
    meter.start_round()
    clock.now = 11.0
    meter.end_round("bye")
    stats = meter.stats()
    assert stats.generation_seconds == 3.0
    assert stats.total_seconds == 11.0
    assert stats.output_tokens >= 3


def test_meter_sums_token_use_of_rounds() -> None:
    """
    Add the token use of every round of an answer
    """
    meter = GenerationMeter(FakeClock())
    meter.add_usage(AnswerTokens(input=100, thinking=5, actions=3, text=2, output=10))
    meter.add_usage(AnswerTokens(input=150, text=4, output=4))
    assert meter.stats().tokens == AnswerTokens(input=250, thinking=5, actions=3, text=6, output=14)


def test_stats_columns_are_empty_without_stats() -> None:
    """
    Leave every stats column empty for messages that are not answers
    """
    assert set(stats_columns(None).values()) == {None}


def test_stats_columns_store_token_use() -> None:
    """
    Store the token use next to speed and duration
    """
    stats = GenerationStats(7, 1.0, 2.0, AnswerTokens(input=100, thinking=5, actions=3, text=2, output=10))
    columns = stats_columns(stats)
    assert columns["input_tokens"] == 100 and columns["generated_tokens"] == 10
    assert (columns["thinking_tokens"], columns["action_tokens"], columns["text_tokens"]) == (5, 3, 2)
    assert columns["output_tokens"] == 7


def test_round_tokens_count_native_calls_as_actions() -> None:
    """
    Count native tool calls as actions and the reply as text
    """
    turn = ChatTurn("Claude", "model", "Looking.", [NativeCall("c1", "list_projects", {"q": "alpha"})], input_tokens=50)
    tokens = round_tokens(turn)
    assert tokens.input == 50 and tokens.actions > 0 and tokens.text > 0 and tokens.thinking == 0
    assert tokens.output == tokens.actions + tokens.text


def test_round_tokens_split_text_protocol_calls() -> None:
    """
    Count ```tool blocks written in the text as actions
    """
    block = '```tool\n{"name": "list_projects", "arguments": {}}\n```'
    tokens = round_tokens(ChatTurn("llama", "small", f"Checking.\n{block}"))
    assert tokens.actions > 0 and tokens.text > 0


def test_round_tokens_take_hidden_reasoning_from_provider_total() -> None:
    """
    Count as thinking what the provider billed beyond the visible output
    """
    turn = ChatTurn("OpenAI", "o", "Hi", thinking="", output_tokens=500)
    tokens = round_tokens(turn)
    assert tokens.output == 500 and tokens.thinking == 500 - tokens.text
