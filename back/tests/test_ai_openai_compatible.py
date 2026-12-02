import json
from collections.abc import Iterator, Mapping
from types import TracebackType
from typing import Self

import pytest

from controllers.AiUsage import UsageEntry
from tools import ai

SETTINGS = {
    "chat_type": "DeepSeek",
    "chat_model": "deepseek-chat",
    "deepseek_api_key": "secret",
    "chat_llm_timeout_seconds": 5,
    "ai_style_instruction": "",
}


class FakeStream:
    """Streamed chat completion answering two chunks."""

    status_code = 200
    text = ""

    def __enter__(self) -> Self:
        """
        Enter the context

        Returns:
            FakeStream: itself
        """
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        value: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        """
        Leave the context

        Args:
            kind (type[BaseException] | None): exception type
            value (BaseException | None): exception
            trace (TracebackType | None): traceback
        Returns:
            None
        """

    def iter_lines(self) -> Iterator[bytes]:
        """
        Yield server-sent events

        Returns:
            Iterator[bytes]: lines
        """
        for text in ("Hel", "lo"):
            yield f"data: {json.dumps({'choices': [{'delta': {'content': text}}]})}".encode()
        yield b"data: [DONE]"


def fake_setting(key: str, default: object = None) -> object:
    """
    Read a test setting

    Args:
        key (str): key
        default (object): fallback
    Returns:
        object: value
    """
    return SETTINGS.get(key, default)


def test_deepseek_chat_sends_plain_text_to_its_endpoint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Call the DeepSeek URL with its key and string message contents

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    sent: dict[str, object] = {}

    def fake_post(
        url: str,
        headers: Mapping[str, str],
        json: Mapping[str, object],
        **kwargs: object,
    ) -> FakeStream:
        """
        Record the request

        Args:
            url (str): URL
            headers (Mapping[str, str]): headers
            json (Mapping[str, object]): payload
            **kwargs (object): other options
        Returns:
            FakeStream: answer
        """
        sent.update(url=url, headers=headers, payload=json)
        return FakeStream()

    monkeypatch.setattr(ai, "get_setting", fake_setting)
    monkeypatch.setattr(ai.requests, "post", fake_post)
    monkeypatch.setattr(ai, "task_instruction", lambda setting_prefix: "")
    messages = [
        {
            "role": "user",
            "content": [{"type": "text", "text": "a"}, {"type": "text", "text": "b"}],
        }
    ]
    assert ai.request_chat_llm("chat", messages)[2] == "Hello"
    assert sent["url"] == "https://api.deepseek.com/chat/completions"
    assert sent["headers"] == {
        "Authorization": "Bearer secret",
        "Content-Type": "application/json",
    }
    payload = sent["payload"]
    assert isinstance(payload, dict)
    assert payload["messages"] == [{"role": "user", "content": "a\nb"}]


def test_deepseek_has_no_vision() -> None:
    """
    Never send images to DeepSeek

    Returns:
        None
    """
    assert not ai.provider_supports_vision("DeepSeek", "deepseek-chat")


def test_groq_chat_uses_its_endpoint_and_keeps_parts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Call the Groq URL with its key and OpenAI-style content parts

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    sent: dict[str, object] = {}

    def fake_post(
        url: str,
        headers: Mapping[str, str],
        json: Mapping[str, object],
        **kwargs: object,
    ) -> FakeStream:
        """
        Record the request

        Args:
            url (str): URL
            headers (Mapping[str, str]): headers
            json (Mapping[str, object]): payload
            **kwargs (object): other options
        Returns:
            FakeStream: answer
        """
        sent.update(url=url, headers=headers, payload=json)
        return FakeStream()

    settings = {**SETTINGS, "chat_type": "Groq", "groq_api_key": "gsk"}
    monkeypatch.setattr(
        ai, "get_setting", lambda key, default=None: settings.get(key, default)
    )
    monkeypatch.setattr(ai.requests, "post", fake_post)
    monkeypatch.setattr(ai, "task_instruction", lambda setting_prefix: "")
    parts = [{"type": "text", "text": "a"}]
    assert (
        ai.request_chat_llm("chat", [{"role": "user", "content": parts}])[2] == "Hello"
    )
    assert sent["url"] == "https://api.groq.com/openai/v1/chat/completions"
    assert sent["headers"] == {
        "Authorization": "Bearer gsk",
        "Content-Type": "application/json",
    }
    payload = sent["payload"]
    assert isinstance(payload, dict)
    assert payload["messages"] == [{"role": "user", "content": parts}]


def test_groq_vision_only_for_multimodal_models() -> None:
    """
    Send images only to Groq's multimodal models

    Returns:
        None
    """
    assert ai.provider_supports_vision(
        "Groq", "meta-llama/llama-4-scout-17b-16e-instruct"
    )
    assert not ai.provider_supports_vision("Groq", "llama-3.3-70b-versatile")


class UsageTailStream(FakeStream):
    """Stream ending with chunks that carry no text, as Albert sends them."""

    def iter_lines(self) -> Iterator[bytes]:
        """
        Yield one text chunk, then textless chunks

        Returns:
            Iterator[bytes]: lines
        """
        yield b'data: {"choices": [{"delta": {"content": "Hi"}}]}'
        yield b'data: {"choices": [{"delta": {"content": null}}]}'
        yield b'data: {"choices": [], "usage": {"total_tokens": 3}}'
        yield b"data: [DONE]"


@pytest.mark.parametrize("request_kind", ["chat", "prompt"])
def test_textless_chunks_are_ignored_silently(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    request_kind: str,
) -> None:
    """
    Do not warn about chunks without choices or content

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
        caplog (pytest.LogCaptureFixture): captured logs
        request_kind (str): chat or one-shot request
    Returns:
        None
    """
    monkeypatch.setattr(ai, "get_setting", fake_setting)
    monkeypatch.setattr(ai.requests, "post", lambda *args, **kwargs: UsageTailStream())
    if request_kind == "chat":
        messages = [{"role": "user", "content": [{"type": "text", "text": "a"}]}]
        answer = ai.request_chat_llm("chat", messages)[2]
    else:
        answer = ai.request_llm("chat", "a")[2]
    assert answer == "Hi"
    assert "Malformed" not in caplog.text


class UsageStream(FakeStream):
    """Streamed chat completion ending with a usage chunk."""

    def iter_lines(self) -> Iterator[bytes]:
        """
        Yield server-sent events, the last one carrying the usage

        Returns:
            Iterator[bytes]: lines
        """
        yield from list(super().iter_lines())[:-1]
        usage = {"prompt_tokens": 11, "completion_tokens": 2}
        yield f"data: {json.dumps({'choices': [], 'usage': usage})}".encode()
        yield b"data: [DONE]"


def test_deepseek_chat_asks_and_records_usage(
    monkeypatch: pytest.MonkeyPatch, recorded_usage: list[UsageEntry]
) -> None:
    """
    Ask DeepSeek for stream usage and record the counts it reports

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
        recorded_usage (list[UsageEntry]): recorded entries
    Returns:
        None
    """
    sent: dict[str, object] = {}

    def fake_post(url: str, json: Mapping[str, object], **kwargs: object) -> UsageStream:
        """
        Record the payload

        Args:
            url (str): URL
            json (Mapping[str, object]): payload
            **kwargs (object): other options
        Returns:
            UsageStream: answer
        """
        sent.update(payload=json)
        return UsageStream()

    monkeypatch.setattr(ai, "get_setting", fake_setting)
    monkeypatch.setattr(ai.requests, "post", fake_post)
    monkeypatch.setattr(ai, "task_instruction", lambda setting_prefix: "")
    parts = [{"type": "text", "text": "a"}]
    assert ai.request_chat_llm("chat", [{"role": "user", "content": parts}])[2] == "Hello"
    payload = sent["payload"]
    assert isinstance(payload, dict)
    assert payload["stream_options"] == {"include_usage": True}
    assert recorded_usage == [
        UsageEntry("DeepSeek", "deepseek-chat", "chat", 11, 2, False)
    ]


def test_groq_chat_estimates_without_usage(
    monkeypatch: pytest.MonkeyPatch, recorded_usage: list[UsageEntry]
) -> None:
    """
    Send no stream_options to Groq and estimate counts it did not report

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
        recorded_usage (list[UsageEntry]): recorded entries
    Returns:
        None
    """
    sent: dict[str, object] = {}

    def fake_post(url: str, json: Mapping[str, object], **kwargs: object) -> FakeStream:
        """
        Record the payload

        Args:
            url (str): URL
            json (Mapping[str, object]): payload
            **kwargs (object): other options
        Returns:
            FakeStream: answer
        """
        sent.update(payload=json)
        return FakeStream()

    settings = {**SETTINGS, "chat_type": "Groq", "groq_api_key": "gsk"}
    monkeypatch.setattr(
        ai, "get_setting", lambda key, default=None: settings.get(key, default)
    )
    monkeypatch.setattr(ai.requests, "post", fake_post)
    monkeypatch.setattr(ai, "task_instruction", lambda setting_prefix: "")
    parts = [{"type": "text", "text": "a"}]
    ai.request_chat_llm("chat", [{"role": "user", "content": parts}])
    payload = sent["payload"]
    assert isinstance(payload, dict)
    assert "stream_options" not in payload
    [entry] = recorded_usage
    assert entry.estimated
    assert entry.output_tokens > 0
