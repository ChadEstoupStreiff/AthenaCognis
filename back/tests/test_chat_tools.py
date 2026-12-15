"""Chat generation with tools, and the retrieval index status."""

import json
import threading
import time
from collections.abc import Callable
from datetime import datetime

import pytest
from conftest import SessionFactory
from fastapi import HTTPException

import controllers.ChatManager as chat_module
from controllers.assistant.approval import DECLINED_RESULT
from controllers.assistant.catalog import tool_summaries
from controllers.assistant.config import load_config
from controllers.assistant.loop import EDITED_NOTE
from controllers.ChatManager import ChatManager, SessionRun
from tools import chat_turn
from tools.chat_turn import ChatTurn, NativeCall, ToolsUnsupportedError
from controllers.rag_index import RagIndex
from db.models import ChatMessage, ChatSession, Embedding, Project, Setting, Summary
from views.settings import format_value

WAIT_ATTEMPTS = 200
WAIT_STEP_SECONDS = 0.01
TOOL_CALL = '```tool\n{"name": "list_projects", "arguments": {}}\n```'
TITLE_MODULE = "controllers.assistant.chat_title"
MODEL_CALL_MODULE = "controllers.assistant.model_call"
TITLE_ANSWER = '{"title": "Project list", "description": "Which projects exist."}'


@pytest.fixture
def chat(session_factory: SessionFactory, monkeypatch: pytest.MonkeyPatch) -> list[list[dict[str, object]]]:
    """
    A chat session with one question and a scripted model (tool call, then answer)

    Args:
        session_factory (SessionFactory): test database
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        list[list[dict[str, object]]]: conversations sent to the model
    """
    modules = ("controllers.ChatManager", "controllers.assistant.read_tools", "controllers.rag_index", TITLE_MODULE)
    for module in modules:
        monkeypatch.setattr(f"{module}.get_db", session_factory)
    with session_factory() as db:
        db.add_all([ChatSession(id="s1", title="t", date=datetime.now()), Project(name="Alpha", color="#000")])
        db.add(ChatMessage(session_id="s1", user="user", content="Which projects?", date=datetime.now()))
        db.commit()
    answers = [TOOL_CALL, "You have Alpha.", "OK"]
    sent: list[list[dict[str, object]]] = []

    def fake_turn(prefix: str, messages: list[dict[str, object]], tools: object = None, **kwargs: object) -> ChatTurn:
        sent.append(messages)
        routing = kwargs.get("routing")
        provider, model = routing if isinstance(routing, tuple) else ("Claude", "model")
        return ChatTurn(provider, model, answers.pop(0))

    monkeypatch.setattr(f"{MODEL_CALL_MODULE}.request_chat_turn", fake_turn)
    monkeypatch.setattr(f"{MODEL_CALL_MODULE}.read_routing", lambda prefix: ("Claude", "model"))
    monkeypatch.setattr(f"{TITLE_MODULE}.request_llm", lambda prefix, prompt: ("Claude", "model", TITLE_ANSWER))
    monkeypatch.setattr(chat_module, "get_model_context_tokens", lambda ai_type, model: 100000)
    return sent


def save_setting(session_factory: SessionFactory, key: str, value: object) -> None:
    """
    Store a setting

    Args:
        session_factory (SessionFactory): test database
        key (str): key
        value (object): value
    Returns:
        None
    """
    with session_factory() as db:
        db.merge(Setting(key=key, value=format_value(value)))
        db.commit()


def stored_answer(session_factory: SessionFactory) -> ChatMessage:
    """
    Read the stored answer of session s1

    Args:
        session_factory (SessionFactory): test database
    Returns:
        ChatMessage: answer
    """
    with session_factory() as db:
        return db.query(ChatMessage).filter(ChatMessage.user != "user").one()


def test_answer_runs_tools_and_stores_the_trace(
    chat: list[list[dict[str, object]]], session_factory: SessionFactory
) -> None:
    """
    Teach the tools, run the call, store the final answer and the tool trace
    """
    save_setting(session_factory, "chat_rag_enabled", False)
    save_setting(session_factory, "chat_native_tools", False)
    ChatManager._sessions["s1"] = SessionRun()
    ChatManager._run_generation("s1")
    answer = stored_answer(session_factory)
    assert answer.content == "You have Alpha." and answer.user == "Claude - model"
    trace = json.loads(answer.tools)
    assert trace[0]["name"] == "list_projects" and "Alpha" in trace[0]["result"]
    system_text = " ".join(part["text"] for part in chat[0][0]["content"])  # type: ignore[union-attr]
    assert "list_projects" in system_text and "```tool" in system_text
    assert answer.output_tokens > 0
    assert answer.total_seconds >= answer.generation_seconds >= 0
    assert answer.action_tokens > 0 and answer.text_tokens > 0
    assert answer.generated_tokens == answer.thinking_tokens + answer.action_tokens + answer.text_tokens


def test_tools_off_means_one_plain_generation(
    chat: list[list[dict[str, object]]], session_factory: SessionFactory
) -> None:
    """
    Skip the tool prompt and loop when the master switch is off
    """
    save_setting(session_factory, "chat_tools_enabled", False)
    save_setting(session_factory, "chat_rag_enabled", False)
    ChatManager._sessions["s1"] = SessionRun()
    ChatManager._run_generation("s1")
    assert len(chat) == 1
    assert stored_answer(session_factory).tools is None


def test_conversation_model_replaces_the_settings(
    chat: list[list[dict[str, object]]], session_factory: SessionFactory
) -> None:
    """
    Answer with the provider and model chosen for the conversation, and follow the settings once reset
    """
    save_setting(session_factory, "chat_tools_enabled", False)
    save_setting(session_factory, "chat_rag_enabled", False)
    assert ChatManager.set_routing("s1", (" openai ", "gpt-x")) == {"ai_type": "openai", "model": "gpt-x"}
    ChatManager._sessions["s1"] = SessionRun()
    ChatManager._run_generation("s1")
    assert stored_answer(session_factory).user.endswith("gpt-x")
    ChatManager.set_routing("s1", None)
    assert ChatManager.session_routing("s1") is None


def test_conversation_model_needs_both_values(chat: list[list[dict[str, object]]]) -> None:
    """
    Refuse a provider without a model, and an unknown session
    """
    with pytest.raises(HTTPException) as refused:
        ChatManager.set_routing("s1", ("openai", " "))
    assert refused.value.status_code == 400
    with pytest.raises(HTTPException) as missing:
        ChatManager.set_routing("nope", ("openai", "gpt-x"))
    assert missing.value.status_code == 404


def test_index_status_counts_summarized_files(session_factory: SessionFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Count summarized files and those already indexed; list the missing ones
    """
    monkeypatch.setattr("controllers.rag_index.get_db", session_factory)
    with session_factory() as db:
        for name in ("a", "b"):
            db.add(Summary(file=name, date=datetime.now(), summary="s", keywords="[]"))
        db.add(Embedding(file="a", date=datetime.now(), vector="[]"))
        db.commit()
    status = RagIndex.status()
    assert (status.indexed, status.indexable) == (1, 2)
    assert RagIndex.missing_files() == ["b"]


def test_auto_index_follows_the_setting(session_factory: SessionFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Skip indexing a new summary when auto-indexing is off
    """
    calls: list[str] = []
    monkeypatch.setattr("controllers.rag_index.SummarizeManager.get", lambda file: {"summary": "s"})
    monkeypatch.setattr("controllers.EmbeddingManager.EmbeddingManager.generate", calls.append)
    save_setting(session_factory, "chat_rag_auto_index", False)
    RagIndex.on_summary("x")
    assert calls == []
    save_setting(session_factory, "chat_rag_auto_index", True)
    RagIndex.on_summary("x")
    assert calls == ["x"]


def run_in_background(chat_id: str) -> threading.Thread:
    """
    Start a generation in a thread (ask-first waits for a decision)

    Args:
        chat_id (str): session id
    Returns:
        threading.Thread: running thread
    """
    thread = threading.Thread(target=ChatManager._run_generation, args=(chat_id,))
    thread.start()
    return thread


def wait_for_pending(chat_id: str) -> list[dict[str, object]]:
    """
    Wait until the generation asks for approval

    Args:
        chat_id (str): session id
    Returns:
        list[dict[str, object]]: pending calls
    """
    for _attempt in range(WAIT_ATTEMPTS):
        pending = ChatManager.is_running(chat_id).get("pending") or []
        if pending:
            return pending
        time.sleep(WAIT_STEP_SECONDS)
    raise AssertionError("The generation never asked for approval.")


def test_ask_first_runs_approved_calls(
    chat: list[list[dict[str, object]]], session_factory: SessionFactory
) -> None:
    """
    Wait for approval, show the pending call, then run it once approved
    """
    save_setting(session_factory, "chat_rag_enabled", False)
    ChatManager._sessions["s1"] = SessionRun(ask_tools=["list_projects"])
    thread = run_in_background("s1")
    assert wait_for_pending("s1") == [{"name": "list_projects", "arguments": {}, "reason": None}]
    ChatManager.approve("s1", [True])
    thread.join(timeout=5)
    trace = json.loads(stored_answer(session_factory).tools)
    assert trace[0]["ok"] and "Alpha" in trace[0]["result"]
    system_text = " ".join(part["text"] for part in chat[0][0]["content"])  # type: ignore[union-attr]
    assert "approves each call to these tools before it runs: list_projects" in system_text


def test_ask_first_declined_calls_do_not_run(
    chat: list[list[dict[str, object]]], session_factory: SessionFactory
) -> None:
    """
    Report a declined call to the model without running it
    """
    save_setting(session_factory, "chat_rag_enabled", False)
    ChatManager._sessions["s1"] = SessionRun(ask_tools=["list_projects"])
    thread = run_in_background("s1")
    wait_for_pending("s1")
    with pytest.raises(HTTPException):
        ChatManager.approve("s1", [True, False])
    ChatManager.approve("s1", [False])
    thread.join(timeout=5)
    trace = json.loads(stored_answer(session_factory).tools)
    assert trace[0]["ok"] is False and trace[0]["result"] == DECLINED_RESULT


def test_unpicked_tools_are_not_offered(
    chat: list[list[dict[str, object]]], session_factory: SessionFactory
) -> None:
    """
    Offer only the tools picked for the message (none: one plain generation)
    """
    save_setting(session_factory, "chat_rag_enabled", False)
    ChatManager._sessions["s1"] = SessionRun(tool_names=[])
    ChatManager._run_generation("s1")
    assert len(chat) == 1


def test_cancel_releases_a_waiting_answer(
    chat: list[list[dict[str, object]]], session_factory: SessionFactory
) -> None:
    """
    Stop waiting for approval when the user cancels
    """
    save_setting(session_factory, "chat_rag_enabled", False)
    ChatManager._sessions["s1"] = SessionRun(ask_tools=["list_projects"])
    thread = run_in_background("s1")
    wait_for_pending("s1")
    ChatManager.cancel("s1")
    thread.join(timeout=5)
    assert not thread.is_alive()
    assert stored_answer(session_factory).user == "system-cancelled"


def test_unsaved_answer_leaves_a_visible_error(
    chat: list[list[dict[str, object]]], session_factory: SessionFactory
) -> None:
    """
    Store an error message when the answer itself cannot be stored
    """
    ChatManager._finalize("s1", "Claude - model", None, None, None)  # type: ignore[arg-type]
    answer = stored_answer(session_factory)
    assert answer.user == "system-error" and answer.content == chat_module.PERSIST_ERROR_MESSAGE


def test_regenerate_answers_the_last_question_without_a_new_message(
    chat: list[list[dict[str, object]]], session_factory: SessionFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Start an answer for the unanswered question; refuse when the last message is an answer
    """
    save_setting(session_factory, "chat_rag_enabled", False)
    monkeypatch.setattr(ChatManager, "_get_executor", classmethod(lambda cls: InlineExecutor()))
    ChatManager.regenerate("s1", tool_names=[])
    with session_factory() as db:
        assert [message.user for message in db.query(ChatMessage).order_by(ChatMessage.date)] == ["user", "Claude - model"]
    with pytest.raises(HTTPException):
        ChatManager.regenerate("s1")


class InlineExecutor:
    """Executor running work immediately (tests)."""

    def submit(self, function: Callable[..., None], *args: object) -> None:
        """
        Run the work now

        Args:
            function (Callable[..., None]): work
            *args (object): its arguments
        Returns:
            None
        """
        function(*args)


def session_title(session_factory: SessionFactory) -> tuple[str, str | None, bool]:
    """
    Read title, description and auto flag of session s1

    Args:
        session_factory (SessionFactory): test database
    Returns:
        tuple[str, str | None, bool]: title, description, auto_title
    """
    with session_factory() as db:
        session = db.get(ChatSession, "s1")
        assert session is not None
        return str(session.title), session.description, bool(session.auto_title)


def test_first_answer_names_the_conversation(
    chat: list[list[dict[str, object]]], session_factory: SessionFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Title the conversation after its first answer, reporting "titling" until done
    """
    save_setting(session_factory, "chat_rag_enabled", False)
    states: list[str] = []

    def titling_llm(prefix: str, prompt: str) -> tuple[str, str, str]:
        states.append(ChatManager.is_running("s1")["state"])
        assert "You have Alpha." in prompt
        return "Claude", "model", TITLE_ANSWER

    monkeypatch.setattr(f"{TITLE_MODULE}.request_llm", titling_llm)
    ChatManager._sessions["s1"] = SessionRun()
    ChatManager._run_generation("s1")
    assert states == ["titling"]
    assert ChatManager.is_running("s1") == {"state": "not_running"}
    assert session_title(session_factory) == ("Project list", "Which projects exist.", True)


def test_auto_title_setting_off_keeps_the_title(
    chat: list[list[dict[str, object]]], session_factory: SessionFactory
) -> None:
    """
    Leave the title alone when the setting is off
    """
    save_setting(session_factory, "chat_rag_enabled", False)
    save_setting(session_factory, "chat_auto_title", False)
    ChatManager._sessions["s1"] = SessionRun()
    ChatManager._run_generation("s1")
    assert session_title(session_factory)[0] == "t"


def test_renaming_by_hand_stops_auto_titles(
    chat: list[list[dict[str, object]]], session_factory: SessionFactory
) -> None:
    """
    A manual rename turns auto titles off for that conversation; saving unchanged values does not
    """
    ChatManager.edit_chat("s1", "t", "")
    assert session_title(session_factory)[2] is True
    ChatManager.edit_chat("s1", "Mine", "")
    save_setting(session_factory, "chat_rag_enabled", False)
    ChatManager._sessions["s1"] = SessionRun()
    ChatManager._run_generation("s1")
    assert session_title(session_factory) == ("Mine", "", False)


def test_ask_first_runs_calls_with_user_edits(
    chat: list[list[dict[str, object]]], session_factory: SessionFactory
) -> None:
    """
    Refuse edits that do not match the decisions; run an approved call with the user's arguments
    """
    save_setting(session_factory, "chat_rag_enabled", False)
    ChatManager._sessions["s1"] = SessionRun(ask_tools=["list_projects"])
    thread = run_in_background("s1")
    wait_for_pending("s1")
    with pytest.raises(HTTPException):
        ChatManager.approve("s1", [True], edits=[None, None])
    ChatManager.approve("s1", [True], edits=[{"unknown": "dropped"}])
    thread.join(timeout=5)
    trace = json.loads(stored_answer(session_factory).tools)
    assert trace[0]["ok"] and trace[0]["arguments"] == {}
    assert trace[0]["result"].startswith(EDITED_NOTE)


def test_tool_summaries_describe_arguments(session_factory: SessionFactory) -> None:
    """
    List each tool's arguments so the approval card can show and edit them
    """
    summaries = {str(item["name"]): item for item in tool_summaries(load_config())}
    params = summaries["create_task"]["params"]
    assert isinstance(params, list) and params
    assert {"name", "type", "description", "required"} <= set(params[0])


def test_native_calls_go_back_as_tool_messages(
    session_factory: SessionFactory, monkeypatch: pytest.MonkeyPatch, chat: list[list[dict[str, object]]]
) -> None:
    """
    Declare tools to the provider, run its native call, send the result back as a tool message

    Args:
        session_factory (SessionFactory): test database
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
        chat (list[list[dict[str, object]]]): conversations sent to the scripted model
    Returns:
        None
    """
    save_setting(session_factory, "chat_rag_enabled", False)
    declared: list[list[str]] = []
    sent: list[list[dict[str, object]]] = []
    replies = [
        ChatTurn("Claude", "model", "", [NativeCall("c1", "list_projects", {})]),
        ChatTurn("Claude", "model", "You have Alpha.", []),
        ChatTurn("Claude", "model", "OK", []),
    ]

    def native_turn(prefix: str, messages: list[dict[str, object]], tools: object = None, **kwargs: object) -> ChatTurn:
        declared.append([spec.name for spec in tools or []])  # type: ignore[attr-defined]
        sent.append(list(messages))
        return replies.pop(0)

    monkeypatch.setattr(f"{MODEL_CALL_MODULE}.request_chat_turn", native_turn)
    ChatManager._sessions["s1"] = SessionRun()
    ChatManager._run_generation("s1")
    assert stored_answer(session_factory).content == "You have Alpha."
    assert "list_projects" in declared[0]
    system_text = " ".join(part["text"] for part in sent[0][0]["content"])  # type: ignore[union-attr]
    assert "```tool" not in system_text
    call_message, result_message = sent[1][-2], sent[1][-1]
    assert call_message["content"][0]["type"] == "tool_call"  # type: ignore[index]
    assert result_message["role"] == "tool" and "Alpha" in result_message["content"][0]["text"]  # type: ignore[index]


def test_models_refusing_tools_fall_back_to_text_blocks(
    session_factory: SessionFactory, monkeypatch: pytest.MonkeyPatch, chat: list[list[dict[str, object]]]
) -> None:
    """
    Retry with the ```tool block protocol when the model refuses tool definitions, and remember it

    Args:
        session_factory (SessionFactory): test database
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
        chat (list[list[dict[str, object]]]): conversations sent to the scripted model
    Returns:
        None
    """
    save_setting(session_factory, "chat_rag_enabled", False)
    monkeypatch.setattr(chat_turn, "_TEXT_PROTOCOL_MODELS", set())
    answers = [TOOL_CALL, "You have Alpha.", "OK"]
    prompts: list[str] = []

    def picky_turn(prefix: str, messages: list[dict[str, object]], tools: object = None, **kwargs: object) -> ChatTurn:
        if tools:
            raise ToolsUnsupportedError("model does not support tools")
        prompts.append(" ".join(part["text"] for part in messages[0]["content"]))  # type: ignore[union-attr]
        return ChatTurn("llama", "small", answers.pop(0))

    monkeypatch.setattr(f"{MODEL_CALL_MODULE}.request_chat_turn", picky_turn)
    ChatManager._sessions["s1"] = SessionRun()
    ChatManager._run_generation("s1")
    assert stored_answer(session_factory).content == "You have Alpha."
    assert "```tool" in prompts[0]
    assert chat_turn.uses_text_protocol("Claude", "model")


def test_plan_mode_waits_for_the_plan_and_stores_it(
    session_factory: SessionFactory, monkeypatch: pytest.MonkeyPatch, chat: list[list[dict[str, object]]]
) -> None:
    """
    Teach plan mode, wait for the user to approve the plan, then store it with the answer

    Args:
        session_factory (SessionFactory): test database
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
        chat (list[list[dict[str, object]]]): conversations sent to the scripted model
    Returns:
        None
    """
    save_setting(session_factory, "chat_rag_enabled", False)
    save_setting(session_factory, "chat_native_tools", False)
    set_plan = '```tool\n{"name": "set_plan", "arguments": {"steps": ["List projects"]}}\n```'
    update = '```tool\n{"name": "update_plan", "arguments": {"step": 1, "status": "done"}}\n```'
    answers = [set_plan, update, "You have Alpha.", "OK"]
    prompts: list[str] = []

    def planned_turn(prefix: str, messages: list[dict[str, object]], tools: object = None, **kwargs: object) -> ChatTurn:
        prompts.append(" ".join(part["text"] for part in messages[0]["content"]))  # type: ignore[union-attr]
        return ChatTurn("Claude", "model", answers.pop(0))

    monkeypatch.setattr(f"{MODEL_CALL_MODULE}.request_chat_turn", planned_turn)
    ChatManager._sessions["s1"] = SessionRun(plan_mode=True)
    thread = run_in_background("s1")
    pending = wait_for_pending("s1")
    assert pending[0]["name"] == "set_plan" and pending[0]["reason"]
    assert "Plan mode" in prompts[0]
    ChatManager.approve("s1", [True])
    thread.join(timeout=5)
    answer = stored_answer(session_factory)
    assert answer.content == "You have Alpha."
    assert json.loads(answer.plan) == [{"text": "List projects", "status": "done", "note": ""}]


def test_self_check_is_off_unless_enabled(session_factory: SessionFactory) -> None:
    """
    Keep the answer check off by default, on only once the setting is turned on
    """
    assert load_config().self_check is False
    with session_factory() as db:
        db.add(Setting(key="chat_self_check", value=format_value(True)))
        db.commit()
    assert load_config().self_check is True
