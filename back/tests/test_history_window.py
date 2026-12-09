"""Conversation window: newest messages first, running summary of the older ones, context usage."""

from datetime import datetime, timedelta

import pytest
from conftest import SessionFactory

import controllers.ChatManager as chat_module
from controllers.assistant.history_window import SUMMARY_HEADROOM_MESSAGES, first_kept, summary_cutoff
from controllers.ChatManager import ChatManager
from db.models import ChatMessage, ChatSession
from tools.token_limit import sized_image_tokens

MESSAGE_WORDS = 700
MESSAGE_COUNT = 12
SMALL_WINDOW = 6000


@pytest.fixture
def long_chat(session_factory: SessionFactory, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """
    A conversation longer than a small model window; summaries come from a scripted model

    Args:
        session_factory (SessionFactory): test database
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        list[str]: prompts sent to the summarizer
    """
    monkeypatch.setattr(chat_module, "get_db", session_factory)
    monkeypatch.setattr(chat_module, "get_model_context_tokens", lambda ai_type, model: SMALL_WINDOW)
    start = datetime(2026, 1, 1)
    with session_factory() as db:
        db.add(ChatSession(id="s1", title="t", date=start))
        for index in range(MESSAGE_COUNT):
            db.add(ChatMessage(
                id=f"m{index:02d}",
                session_id="s1",
                user="user" if index % 2 == 0 else "Claude - model",
                content=f"message {index} " + "word " * MESSAGE_WORDS,
                date=start + timedelta(minutes=index),
            ))
        db.commit()
    prompts: list[str] = []

    def summarizer(prefix: str, messages: list[dict[str, object]], **kwargs: object) -> tuple[str, str, str]:
        prompts.append(str(messages[0]["content"][0]["text"]))  # type: ignore[index]
        return "Claude", "model", f"summary {len(prompts)}"

    monkeypatch.setattr(chat_module, "request_chat_llm", summarizer)
    return prompts


def test_first_kept_fills_from_the_newest() -> None:
    """
    Keep the newest messages that fit, always the latest one
    """
    assert first_kept([5, 5, 5], 100) == 0
    assert first_kept([5, 5, 5], 11) == 1
    assert first_kept([5, 5, 50], 10) == 2
    assert summary_cutoff(3, 20) == 3 + SUMMARY_HEADROOM_MESSAGES
    assert summary_cutoff(3, 5) == 4


def test_older_messages_are_summarized_once_then_reused(long_chat: list[str], session_factory: SessionFactory) -> None:
    """
    Summarize the messages that no longer fit, store the summary, and reuse it while it covers them

    Args:
        long_chat (list[str]): prompts sent to the summarizer
        session_factory (SessionFactory): test database
    Returns:
        None
    """
    window = ChatManager.prompt_window("s1", summarize=True)
    assert len(long_chat) == 1 and "message 0 " in long_chat[0]
    system_text = " ".join(part["text"] for part in window.messages[0]["content"])  # type: ignore[index, union-attr]
    assert "summary 1" in system_text
    usage = window.usage
    assert usage.summarized_messages > 0 and usage.pending_messages == 0
    assert len(window.messages) - 1 == MESSAGE_COUNT - usage.summarized_messages
    assert usage.used_tokens <= usage.budget_tokens
    with session_factory() as db:
        assert db.get(ChatSession, "s1").history_summary == "summary 1"  # type: ignore[union-attr]
    ChatManager.prompt_window("s1", summarize=True)
    assert len(long_chat) == 1


def test_usage_reports_pending_messages_without_summarizing(long_chat: list[str]) -> None:
    """
    Report older messages a summary does not cover yet, without calling the model

    Args:
        long_chat (list[str]): prompts sent to the summarizer
    Returns:
        None
    """
    usage = ChatManager.prompt_window("s1").usage
    assert long_chat == [] and usage.pending_messages > 0 and usage.summarized_messages == 0
    assert usage.window_tokens == SMALL_WINDOW and usage.total_messages == MESSAGE_COUNT


def test_image_tokens_follow_each_provider() -> None:
    """
    Count image tokens with each provider's rule
    """
    assert sized_image_tokens(1000, 1000, "Claude") == 1334
    assert sized_image_tokens(4000, 4000, "Claude") == 1600
    assert sized_image_tokens(1024, 1024, "ChatGPT") == 85 + 170 * 4
    assert sized_image_tokens(300, 300, "Gemini") == 258
    assert sized_image_tokens(1024, 1024, "Mistral") == 64 * 64
    assert sized_image_tokens(1024, 1024, "llama") == 300
