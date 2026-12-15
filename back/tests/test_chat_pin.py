"""Pinned conversations: stored on the session and listed with it."""

from datetime import datetime

import pytest
from conftest import SessionFactory
from fastapi import HTTPException

from controllers import ChatManager as chat_manager_module
from controllers.ChatManager import ChatManager
from db import ChatSession


def test_set_pinned_stores_the_flag_and_lists_it(
    session_factory: SessionFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    set_pinned pins then unpins a conversation; the list carries the flag, unknown ids are 404

    Args:
        session_factory (SessionFactory): test database
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    """
    monkeypatch.setattr(chat_manager_module, "get_db", session_factory)
    with session_factory() as db:
        db.add(ChatSession(id="s1", title="Plan", date=datetime(2026, 1, 1)))
        db.commit()
    assert [chat["pinned"] for chat in ChatManager.list_chats()] == [False]
    assert ChatManager.set_pinned("s1", True) == {"id": "s1", "pinned": True}
    assert [chat["pinned"] for chat in ChatManager.list_chats()] == [True]
    ChatManager.set_pinned("s1", False)
    assert [chat["pinned"] for chat in ChatManager.list_chats()] == [False]
    with pytest.raises(HTTPException) as raised:
        ChatManager.set_pinned("gone", True)
    assert raised.value.status_code == 404
