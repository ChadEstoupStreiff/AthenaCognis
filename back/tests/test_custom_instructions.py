"""Custom chat instructions: system prompt composition and settings wiring."""

from datetime import datetime

import pytest
from conftest import SessionFactory

from controllers.assistant.custom_instructions import (
    CUSTOM_INSTRUCTIONS_HEADER,
    CUSTOM_INSTRUCTIONS_SETTING,
    with_custom_instructions,
)
from controllers.ChatManager import ChatManager
from db.models import ChatMessage, ChatSession, Setting
from views.settings import format_value


def test_empty_instructions_keep_the_prompt() -> None:
    """
    Leave the system prompt untouched when there are no instructions
    """
    assert with_custom_instructions("Base", "  \n ") == "Base"


def test_instructions_are_appended_under_a_header() -> None:
    """
    Append trimmed instructions after the base prompt
    """
    assert with_custom_instructions("Base", "  Answer in French. ") == f"Base\n\n{CUSTOM_INSTRUCTIONS_HEADER}\nAnswer in French."


def test_instructions_reach_the_system_message(
    session_factory: SessionFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Send the stored instructions to the model in the system message
    """
    monkeypatch.setattr("controllers.ChatManager.get_db", session_factory)
    monkeypatch.setattr("controllers.ChatManager.get_model_context_tokens", lambda ai_type, model: 100000)
    with session_factory() as db:
        db.add(Setting(key=CUSTOM_INSTRUCTIONS_SETTING, value=format_value("Always answer like a pirate.")))
        db.add(ChatSession(id="s1", title="t", date=datetime.now()))
        db.add(ChatMessage(session_id="s1", user="user", content="Hi", date=datetime.now()))
        db.commit()
    messages, _files, _calendars = ChatManager.build_messages("s1")
    assert messages[0]["role"] == "system"
    assert "Always answer like a pirate." in messages[0]["content"][0]["text"]
