"""Native tool calling per provider: message formats, streamed call assembly, refusal fallback."""

import json
from collections.abc import Iterator

import pytest

from tools import ai
from tools.chat_turn import (
    Collector,
    NativeCall,
    ToolSpec,
    ToolsUnsupportedError,
    claude_messages,
    decoded_call,
    gemini_contents,
    openai_messages,
    read_claude_event,
    read_gemini_parts,
    read_openai_call_deltas,
    refuses_tools,
    request_chat_turn,
)

CALL = {"type": "tool_call", "id": "c1", "name": "search_files", "arguments": {"query": "budget"}, "meta": None}
RESULT = {"type": "tool_result", "id": "c1", "name": "search_files", "text": "2 files", "ok": True}
ROUND = [
    {"role": "system", "content": [{"type": "text", "text": "Be brief."}]},
    {"role": "user", "content": [{"type": "text", "text": "Find the budget"}]},
    {"role": "assistant", "content": [CALL]},
    {"role": "tool", "content": [RESULT]},
]
SPEC = ToolSpec("search_files", "Search files.", {"type": "object", "properties": {"query": {"type": "string"}}})


class FakeStream:
    """Streamed HTTP answer with a status and lines."""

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
        self.status_code = status
        self.text = text
        self._lines = lines

    def __enter__(self) -> "FakeStream":
        """
        Open

        Returns:
            FakeStream: itself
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

    def iter_lines(self) -> Iterator[bytes]:
        """
        Stream lines

        Returns:
            Iterator[bytes]: encoded lines
        """
        return iter(line.encode() for line in self._lines)


def test_openai_rounds_use_tool_calls_and_tool_messages() -> None:
    """
    Send native calls as assistant tool_calls and results as tool messages
    """
    converted = openai_messages(ROUND, "ChatGPT", False)
    assert converted[2]["tool_calls"][0]["function"] == {"name": "search_files", "arguments": '{"query": "budget"}'}
    assert converted[3] == {"role": "tool", "tool_call_id": "c1", "name": "search_files", "content": "2 files"}


def test_openai_call_fragments_are_assembled_by_index() -> None:
    """
    Join streamed argument fragments of each call
    """
    pending: dict[int, dict[str, object]] = {}
    chunks = [
        {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "c1", "function": {"name": "search_files", "arguments": '{"qu'}}]}}]},
        {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": 'ery": "x"}'}}]}}]},
    ]
    for chunk in chunks:
        read_openai_call_deltas(pending, chunk)  # type: ignore[arg-type]
    slot = pending[0]
    assert decoded_call(str(slot["id"]), str(slot["name"]), slot["arguments"]) == NativeCall("c1", "search_files", {"query": "x"})
    assert decoded_call("c2", "x", "{bad").error is not None


def test_claude_results_are_user_tool_result_blocks() -> None:
    """
    Send results to Claude as tool_result blocks and calls as tool_use blocks; stream tool input fragments
    """
    system, converted = claude_messages(ROUND)
    assert system == "Be brief."
    assert converted[1]["content"][0] == {"type": "tool_use", "id": "c1", "name": "search_files", "input": {"query": "budget"}}
    assert converted[2]["content"][0]["tool_use_id"] == "c1" and converted[2]["role"] == "user"
    blocks: dict[int, dict[str, str]] = {}
    collector = Collector(None)
    events = [
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Looking."}},
        {"type": "content_block_start", "index": 1, "content_block": {"type": "tool_use", "id": "t1", "name": "search_files"}},
        {"type": "content_block_delta", "index": 1, "delta": {"type": "input_json_delta", "partial_json": '{"query":'}},
        {"type": "content_block_delta", "index": 1, "delta": {"type": "input_json_delta", "partial_json": ' "b"}'}},
    ]
    for event in events:
        read_claude_event(event, blocks, collector)  # type: ignore[arg-type]
    assert collector.text == "Looking." and json.loads(blocks[1]["json"]) == {"query": "b"}


def test_gemini_keeps_thought_signatures_and_skips_thoughts() -> None:
    """
    Read function calls with their thought signature and send it back with the call
    """
    collector = Collector(None)
    chunk = {
        "candidates": [{
            "content": {"parts": [
                {"text": "thinking", "thought": True},
                {"text": "Sure."},
                {"functionCall": {"name": "search_files", "args": {"query": "b"}}, "thoughtSignature": "sig"},
            ]}
        }]
    }
    read_gemini_parts(chunk, collector)
    assert collector.text == "Sure."
    call = collector.calls[0]
    assert call.name == "search_files" and call.meta == {"thoughtSignature": "sig"}
    round_trip = [ROUND[1], {"role": "assistant", "content": [{**CALL, "meta": call.meta}]}, ROUND[3]]
    _system, contents = gemini_contents(round_trip)
    assert contents[1]["parts"][0]["thoughtSignature"] == "sig"
    assert contents[2]["parts"][0]["functionResponse"] == {"name": "search_files", "response": {"result": "2 files"}}


def test_refusals_of_tools_are_recognized() -> None:
    """
    Treat client errors mentioning tools as a refusal of tool definitions
    """
    assert refuses_tools(400, '{"error": "llama3 does not support tools"}')
    assert not refuses_tools(401, "bad key")
    assert not refuses_tools(400, "context too long")


def test_request_declares_tools_and_raises_on_refusal(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Declare tools in the payload; turn a refusal into ToolsUnsupportedError; return native calls

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    payloads: list[dict[str, object]] = []
    stream = [
        'data: {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "c9", "function": {"name": "search_files", "arguments": "{}"}}]}}]}',
        "data: [DONE]",
    ]

    def fake_post(url: str, **kwargs: object) -> FakeStream:
        payloads.append(kwargs["json"])  # type: ignore[arg-type]
        return FakeStream(200, stream)

    monkeypatch.setattr(ai, "get_setting", lambda key, default=None: default)
    monkeypatch.setattr(ai, "task_instruction", lambda prefix: "")
    monkeypatch.setattr(ai, "finish_call", lambda *args: args)
    monkeypatch.setattr(ai.requests, "post", fake_post)
    turn = request_chat_turn("chat", list(ROUND[:2]), [SPEC], routing=("ChatGPT", "gpt"))
    assert turn.calls == [NativeCall("c9", "search_files", {})]
    assert payloads[0]["tools"][0]["function"]["name"] == "search_files"  # type: ignore[index]
    monkeypatch.setattr(ai.requests, "post", lambda url, **kwargs: FakeStream(400, [], "tools are not supported"))
    with pytest.raises(ToolsUnsupportedError):
        request_chat_turn("chat", list(ROUND[:2]), [SPEC], routing=("ChatGPT", "gpt"))
