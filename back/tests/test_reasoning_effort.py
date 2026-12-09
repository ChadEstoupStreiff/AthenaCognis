"""Thinking effort per provider, retry without it when refused, Claude thinking blocks replayed unchanged."""

import pytest

from controllers.assistant.loop import round_messages
from controllers.assistant.protocol import ModelReply, ToolCall
from controllers.assistant.registry import ToolOutcome
from tools import ai, chat_turn
from tools.chat_turn import Collector, claude_messages, read_claude_event, request_chat_turn
from tools.reasoning_effort import (
    claude_fields,
    clean_effort,
    gemini_fields,
    ollama_fields,
    openai_fields,
    refuses_effort,
)


def test_effort_levels_map_to_each_provider() -> None:
    """
    Translate a level into each provider's fields; default sends nothing
    """
    assert claude_fields("default") == {} and openai_fields("ChatGPT", "default") == {}
    assert claude_fields("high")["thinking"] == {"type": "adaptive", "display": "summarized"}
    assert claude_fields("max")["output_config"] == {"effort": "max"}
    assert "thinking" not in claude_fields("off")
    assert openai_fields("ChatGPT", "max") == {"reasoning_effort": "high"}
    assert openai_fields("ChatGPT", "off") == {"reasoning_effort": "minimal"}
    assert openai_fields("Mistral", "high") == {}
    assert gemini_fields("off")["generationConfig"]["thinkingConfig"] == {"thinkingBudget": 0, "includeThoughts": False}
    assert ollama_fields("gpt-oss:20b", "medium") == {"think": "medium"}
    assert ollama_fields("qwen3", "low") == {"think": True} and ollama_fields("qwen3", "off") == {"think": False}
    assert clean_effort("weird") == "default"
    assert refuses_effort(400, "thinking is not supported for this model")
    assert not refuses_effort(401, "thinking")


class Answer:
    """Streamed HTTP answer."""

    def __init__(self, status: int, lines: list[str], text: str = "") -> None:
        """
        Store the answer

        Args:
            status (int): HTTP status
            lines (list[str]): stream lines
            text (str): error body
        Returns:
            None
        """
        self.status_code, self.text, self._lines = status, text, lines

    def __enter__(self) -> "Answer":
        """
        Open

        Returns:
            Answer: itself
        """
        return self

    def __exit__(self, *args: object) -> None:
        """
        Close

        Args:
            *args (object): exception info
        Returns:
            None
        """

    def iter_lines(self) -> list[bytes]:
        """
        Stream lines

        Returns:
            list[bytes]: encoded lines
        """
        return [line.encode() for line in self._lines]


def test_refused_effort_is_retried_without_it_and_remembered(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Retry once without the effort fields when the model refuses them, then stop sending them

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    payloads: list[dict[str, object]] = []

    def post(url: str, **kwargs: object) -> Answer:
        payload = kwargs["json"]
        payloads.append(payload)  # type: ignore[arg-type]
        if "reasoning_effort" in payload:  # type: ignore[operator]
            return Answer(400, [], "Unrecognized request argument: reasoning_effort")
        return Answer(200, ['data: {"choices": [{"delta": {"content": "Hi"}}]}', "data: [DONE]"])

    monkeypatch.setattr(chat_turn, "_NO_EFFORT_MODELS", set())
    monkeypatch.setattr(ai, "get_setting", lambda key, default=None: default)
    monkeypatch.setattr(ai, "task_instruction", lambda prefix: "")
    monkeypatch.setattr(ai, "finish_call", lambda *args: args)
    monkeypatch.setattr(ai.requests, "post", post)
    messages = [{"role": "user", "content": [{"type": "text", "text": "Hello"}]}]
    turn = request_chat_turn("chat", list(messages), routing=("ChatGPT", "gpt-4o"), effort="high")
    assert turn.text == "Hi" and len(payloads) == 2
    request_chat_turn("chat", list(messages), routing=("ChatGPT", "gpt-4o"), effort="high")
    assert len(payloads) == 3 and "reasoning_effort" not in payloads[2]


def test_claude_thinking_blocks_are_replayed_with_their_signature() -> None:
    """
    Keep Claude's thinking block and signature, and send the answer's blocks back unchanged
    """
    blocks: dict[int, dict[str, str]] = {}
    collector = Collector(None)
    events = [
        {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking"}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": "Need files."}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "signature_delta", "signature": "sig"}},
        {"type": "content_block_start", "index": 1, "content_block": {"type": "tool_use", "id": "t1", "name": "echo"}},
        {"type": "content_block_delta", "index": 1, "delta": {"type": "input_json_delta", "partial_json": "{}"}},
    ]
    for event in events:
        read_claude_event(event, blocks, collector)  # type: ignore[arg-type]
    assert blocks[0] == {"type": "thinking", "thinking": "Need files.", "signature": "sig"}
    assert collector.thinking == "Need files."
    replayed = [
        {"type": "thinking", "thinking": "Need files.", "signature": "sig"},
        {"type": "tool_use", "id": "t1", "name": "echo", "input": {}},
    ]
    reply = ModelReply("", [ToolCall("echo", {}, id="t1")], replayed)
    round_ = round_messages(reply, reply.calls or [], [ToolOutcome("echo", {}, True, "done")])
    _system, converted = claude_messages(round_)
    assert converted[0]["content"] == replayed
    assert converted[1]["content"][0]["tool_use_id"] == "t1"
