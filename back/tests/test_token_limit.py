import pytest

from tools import ai
from tools.token_limit import (
    IMAGE_TOKEN_ESTIMATE,
    TokenLimitError,
    capped_budget,
    enforce_token_limit,
    messages_tokens,
    parse_token_limit,
)

LIMIT = 50


def use_settings(monkeypatch: pytest.MonkeyPatch, settings: dict[str, object]) -> None:
    """
    Serve test settings to the AI module

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
        settings (dict[str, object]): settings
    Returns:
        None
    """

    def fake_setting(key: str, default: object = None) -> object:
        """
        Read a test setting

        Args:
            key (str): key
            default (object): fallback
        Returns:
            object: value
        """
        return settings.get(key, default)

    monkeypatch.setattr(ai, "get_setting", fake_setting)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, None),
        ("", None),
        ("  ", None),
        (0, None),
        (-5, None),
        (True, None),
        ("abc", None),
        (1000, 1000),
        ("2000", 2000),
        (1500.0, 1500),
    ],
)
def test_parse_token_limit(value: object, expected: int | None) -> None:
    """
    Read numbers, treat empty, non-positive and invalid values as no limit

    Args:
        value (object): stored value
        expected (int | None): limit
    Returns:
        None
    """
    assert parse_token_limit(value) == expected


def test_capped_budget() -> None:
    """
    Shrink the history budget to the limit, keep it without limit

    Returns:
        None
    """
    assert capped_budget(1000, None) == 1000
    assert capped_budget(1000, LIMIT) == LIMIT
    assert capped_budget(10, LIMIT) == 10


def test_messages_tokens_estimates_images() -> None:
    """
    Count text parts and a fixed cost per image

    Returns:
        None
    """
    messages = [
        {"role": "user", "content": [{"type": "image", "path": "/x.png"}]},
        {"role": "user", "content": [{"type": "text", "text": ""}]},
    ]
    assert messages_tokens(messages) == IMAGE_TOKEN_ESTIMATE + messages_tokens(
        [{"role": "user", "content": [{"type": "text", "text": ""}]}]
    )


def test_enforce_allows_without_limit() -> None:
    """
    Send any size when the limit is empty

    Returns:
        None
    """
    enforce_token_limit("chat", 10**9, "")


def test_enforce_refuses_above_limit() -> None:
    """
    Refuse a request one token above the limit, accept one at the limit

    Returns:
        None
    """
    enforce_token_limit("chat", LIMIT, LIMIT)
    with pytest.raises(TokenLimitError, match="limit"):
        enforce_token_limit("chat", LIMIT + 1, LIMIT)


def test_request_llm_not_sent_above_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Never call the provider when the prompt exceeds the task limit

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    use_settings(
        monkeypatch,
        {
            "summarization_type": "DeepSeek",
            "summarization_model": "deepseek-chat",
            "summarization_max_tokens": LIMIT,
            "ai_style_instruction": "",
        },
    )

    def fail_post(*args: object, **kwargs: object) -> None:
        """
        Fail when a request is sent

        Args:
            *args (object): positional arguments
            **kwargs (object): keyword arguments
        Returns:
            None
        Raises:
            AssertionError: always
        """
        raise AssertionError("provider called")

    monkeypatch.setattr(ai.requests, "post", fail_post)
    with pytest.raises(TokenLimitError):
        ai.request_llm("summarization", "word " * (LIMIT * 4))


def test_chat_llm_not_sent_above_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Never call the provider when the chat messages exceed the task limit

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    use_settings(
        monkeypatch,
        {
            "chat_type": "DeepSeek",
            "chat_model": "deepseek-chat",
            "chat_max_tokens": LIMIT,
            "ai_style_instruction": "",
        },
    )
    monkeypatch.setattr(ai.requests, "post", None)
    messages = [{"role": "user", "content": [{"type": "text", "text": "word " * (LIMIT * 4)}]}]
    with pytest.raises(TokenLimitError):
        ai.request_chat_llm("chat", messages)
