"""Live answer events, conversation branches and the context size of the next message."""

import asyncio
import json
from datetime import datetime, timedelta

import pytest
from conftest import SessionFactory
from fastapi import FastAPI
from fastapi.testclient import TestClient

import controllers.ChatManager as chat_module
import views.chat
from controllers.assistant import chat_fork, run_events
from controllers.assistant.chat_fork import ForkError, fork_chat
from db.models import ChatMessage, ChatSession


def collect(states: list[dict[str, object]], wait: bool) -> list[str]:
    """
    Run the event stream over scripted states

    Args:
        states (list[dict[str, object]]): states returned one per poll (the last repeats)
        wait (bool): wait for a just-sent message to start
    Returns:
        list[str]: event blocks
    """
    queue = list(states)

    def read_state() -> dict[str, object]:
        return queue.pop(0) if len(queue) > 1 else queue[0]

    async def gather() -> list[str]:
        return [block async for block in run_events.run_events(read_state, wait)]

    return asyncio.run(gather())


def test_events_send_changes_until_the_answer_ends(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Send each changed state once, wait for a just-sent message, and stop after "not running"

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    monkeypatch.setattr(run_events, "POLL_SECONDS", 0)
    idle = {"state": "not_running"}
    running = {"state": "running", "answer": "Hel"}
    blocks = collect([idle, running, running, {"state": "running", "answer": "Hello"}, idle], wait=True)
    answers = [json.loads(block.removeprefix("data: "))  for block in blocks]
    assert answers == [idle, running, {"state": "running", "answer": "Hello"}, idle]
    assert collect([idle], wait=False) == [run_events.event(idle)]


@pytest.fixture
def conversation(session_factory: SessionFactory, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """
    A conversation of four messages with a summary covering the first one

    Args:
        session_factory (SessionFactory): test database
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        list[str]: message ids, oldest first
    """
    monkeypatch.setattr(chat_fork, "get_db", session_factory)
    monkeypatch.setattr(chat_module, "get_db", session_factory)
    start = datetime(2026, 1, 1)
    ids = [f"m{index}" for index in range(4)]
    with session_factory() as db:
        db.add(ChatSession(id="s1", title="Plan", date=start, history_summary="earlier", summary_until="m0", model="m"))
        for index, message_id in enumerate(ids):
            user = "user" if index % 2 == 0 else "Claude - m"
            db.add(ChatMessage(id=message_id, session_id="s1", user=user, content=f"text {index}", date=start + timedelta(minutes=index)))
        db.commit()
    return ids


def test_fork_copies_the_messages_before_the_edited_one(conversation: list[str], session_factory: SessionFactory) -> None:
    """
    Copy the messages before the edited one into a new conversation, with routing and summary

    Args:
        conversation (list[str]): message ids
        session_factory (SessionFactory): test database
    Returns:
        None
    """
    branch_id = fork_chat("s1", conversation[2])
    with session_factory() as db:
        branch = db.get(ChatSession, branch_id)
        copied = db.query(ChatMessage).filter(ChatMessage.session_id == branch_id).order_by(ChatMessage.date).all()
        assert branch is not None and branch.title == "Plan (edited)" and branch.model == "m"
        assert [message.content for message in copied] == ["text 0", "text 1"]
        assert branch.history_summary == "earlier" and branch.summary_until == copied[0].id
        assert db.query(ChatMessage).filter(ChatMessage.session_id == "s1").count() == 4
    with pytest.raises(ForkError):
        fork_chat("s1", "nope")


def test_context_size_endpoint_reports_usage(conversation: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Serve the context usage of a conversation and of a new one

    Args:
        conversation (list[str]): message ids
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    monkeypatch.setattr(chat_module, "get_model_context_tokens", lambda ai_type, model: 10000)
    app = FastAPI()
    app.include_router(views.chat.router)
    client = TestClient(app)
    usage = client.get("/chat/context/size", params={"session_id": "s1", "tools": ["list_projects"]}).json()
    assert usage["total_messages"] == 4 and usage["budget_tokens"] == 7000
    assert usage["summarized_messages"] == 1 and usage["tools_tokens"] > 0
    assert usage["used_tokens"] > usage["tools_tokens"]
    without_tools = client.get("/chat/context/size", params={"session_id": "s1", "no_tools": "true"}).json()
    assert without_tools["tools_tokens"] == 0
    empty = client.get("/chat/context/size").json()
    assert empty["total_messages"] == 0
    assert client.post("/chat/s1/fork", json={"message_id": "nope"}).status_code == 404
