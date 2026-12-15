from dataclasses import asdict
from typing import Annotated, Dict, List, Literal, Optional, Union

from controllers.assistant.catalog import tool_summaries
from controllers.assistant.chat_fork import ForkError, fork_chat
from controllers.assistant.config import load_config
from controllers.assistant.context_size import context_size
from controllers.assistant.run_events import run_events
from controllers.assistant.context_items import ContextKind, search_items
from controllers.ChatManager import ChatManager
from controllers.rag_index import RagIndex
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, StrictBool, StrictFloat, StrictInt, StrictStr

router = APIRouter(prefix="/chat", tags=["Chat"])


@router.get("/rag/status")
def rag_status() -> Dict[str, object]:
    """
    Report how much of the library retrieval can find

    Returns:
        Dict[str, object]: indexed and indexable files, build progress
    """
    return asdict(RagIndex.status())


@router.post("/rag/index")
def rag_index() -> Dict[str, object]:
    """
    Start indexing the summarized files missing from the retrieval index

    Returns:
        Dict[str, object]: whether a build started, and the status
    """
    started = RagIndex.start()
    return {"started": started, **asdict(RagIndex.status())}


@router.get("/context/search")
def search_context(kind: ContextKind, query: Optional[str] = None) -> List[Dict[str, object]]:
    """
    Search tasks, mail, post-its, people, projects, meetings or time entries to attach or link

    Args:
        kind (ContextKind): item kind
        query (Optional[str]): text to look for; empty lists recent or all items
    Returns:
        List[Dict[str, object]]: items (kind, ref, title, subtitle, date)
    """
    return [asdict(item) for item in search_items(kind, query)]


@router.get("/context/size")
def get_context_size(
    session_id: Optional[str] = None,
    tools: Annotated[Optional[List[str]], Query()] = None,
    no_tools: bool = False,
) -> Dict[str, object]:
    """
    How full the model's context is for the next message (nothing is summarized)

    Args:
        session_id (Optional[str]): conversation id, None for a new conversation
        tools (Optional[List[str]]): tools picked in the composer, None for all allowed
        no_tools (bool): no tool picked (a query string cannot carry an empty list)
    Returns:
        Dict[str, object]: used, budget and window tokens, message counts, tools tokens
    """
    return context_size(session_id, [] if no_tools else tools)


@router.get("/tools")
def list_tools() -> List[Dict[str, object]]:
    """
    List the assistant tools and whether the settings enable them

    Returns:
        List[Dict[str, object]]: name, description, writes, enabled
    """
    return tool_summaries(load_config())


@router.get("/list")
def list_chat_sessions():
    return ChatManager.list_chats()


EditedValue = Union[StrictBool, StrictInt, StrictFloat, StrictStr, List[StrictStr], None]


class ApprovalRequest(BaseModel):
    """Approval per pending tool call, in order."""

    approved: List[bool]
    # Run every later call of this answer without asking again.
    auto_approve_rest: bool = False
    # Arguments as the user edited them, per call (null = run as the model wrote it).
    arguments: Optional[List[Optional[Dict[str, EditedValue]]]] = None


@router.post("/{session_id}/approve")
def approve_tool_calls(session_id: str, request: ApprovalRequest) -> Dict[str, str]:
    """
    Approve or decline the tool calls a running answer waits on (ask-first mode)

    Args:
        session_id (str): session id
        request (ApprovalRequest): decisions
    Returns:
        Dict[str, str]: confirmation
    """
    return ChatManager.approve(session_id, request.approved, request.auto_approve_rest, request.arguments)


@router.get("/{session_id}/is_running")
def is_chat_running(session_id: str):
    return ChatManager.is_running(session_id)


@router.get("/{session_id}/events")
def chat_events(session_id: str, wait: bool = False) -> StreamingResponse:
    """
    Stream the live state of the answer (text, tools, approvals, round) as server-sent events

    Args:
        session_id (str): session id
        wait (bool): keep listening a few seconds when nothing runs yet (message just sent)
    Returns:
        StreamingResponse: text/event-stream ending once the answer is stored
    """
    return StreamingResponse(
        run_events(lambda: ChatManager.is_running(session_id), wait),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


class ForkRequest(BaseModel):
    """Message an edited copy starts from."""

    message_id: str


@router.post("/{session_id}/fork")
def fork_chat_session(session_id: str, request: ForkRequest) -> Dict[str, str]:
    """
    Branch a conversation before one message, to send an edited version of it

    Args:
        session_id (str): conversation id
        request (ForkRequest): first message left out
    Returns:
        Dict[str, str]: id of the new conversation
    Raises:
        HTTPException: 404 when the conversation or the message does not exist
    """
    try:
        return {"id": fork_chat(session_id, request.message_id)}
    except ForkError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@router.post("/{session_id}/cancel")
def cancel_chat(session_id: str):
    return ChatManager.cancel(session_id)


@router.post("/create")
def create_chat_session(title: str):
    return ChatManager.create_chat(title)


@router.put("/{session_id}/edit")
def edit_chat_session(session_id: str, title: str, description: str):
    return ChatManager.edit_chat(session_id, title, description)


class PinRequest(BaseModel):
    """Whether a conversation stays on top of the list."""

    pinned: StrictBool


@router.put("/{session_id}/pin")
def pin_chat_session(session_id: str, request: PinRequest) -> Dict[str, object]:
    """
    Pin a conversation on top of the list, or unpin it

    Args:
        session_id (str): session id
        request (PinRequest): pinned state
    Returns:
        Dict[str, object]: session id and pinned state
    """
    return ChatManager.set_pinned(session_id, request.pinned)


class RoutingRequest(BaseModel):
    """Provider and model of a conversation; both None to follow the Assistant routing settings."""

    ai_type: Optional[str] = None
    model: Optional[str] = None


@router.put("/{session_id}/model")
def set_chat_model(session_id: str, request: RoutingRequest) -> Dict[str, Optional[str]]:
    """
    Choose the provider and model of a conversation

    Args:
        session_id (str): session id
        request (RoutingRequest): provider and model, both None for the settings
    Returns:
        Dict[str, Optional[str]]: stored provider and model
    """
    if request.ai_type is None and request.model is None:
        return ChatManager.set_routing(session_id, None)
    return ChatManager.set_routing(session_id, (request.ai_type or "", request.model or ""))


@router.get("/{session_id}/info")
def get_chat_info(session_id: str):
    return ChatManager.get_chat_info(session_id)


@router.get("/{session_id}/messages")
def get_chat_messages(session_id: str):
    return ChatManager.get_chat_messages(session_id)


@router.delete("/{session_id}")
def delete_chat_session(session_id: str):
    return ChatManager.delete(session_id)


class GenerationOptions(BaseModel):
    """Tools and approval of one answer."""

    # Tools picked for this answer: None = every tool the settings allow, [] = none.
    tools: Optional[List[str]] = None
    # Tools whose calls wait for the user's approval (ask first); the others run at once.
    ask: Optional[List[str]] = None
    # Plan mode: the assistant proposes a plan, reviewed by the user, before acting.
    plan: bool = False
    # Thinking effort: default, off, low, medium, high or max; None for the Assistant setting.
    effort: Optional[Literal["default", "off", "low", "medium", "high", "max"]] = None


@router.post("/{session_id}/regenerate")
def regenerate_answer(session_id: str, options: GenerationOptions) -> Dict[str, str]:
    """
    Answer the last question again (after an error or an answer lost to a restart)

    Args:
        session_id (str): session id
        options (GenerationOptions): tools and approval
    Returns:
        Dict[str, str]: confirmation
    """
    return ChatManager.regenerate(session_id, options.tools, options.ask, options.plan, options.effort)


class AttachmentModel(BaseModel):
    """Task, mail, person, project, meeting or time entry attached to a message."""

    kind: Literal["task", "mail", "contact", "project", "meeting", "calendar"]
    ref: str
    title: str


class ChatMessageRequest(GenerationOptions):
    content: str
    files: Optional[List[str]] = None
    calendars: Optional[List[dict]] = None
    attachments: Optional[List[AttachmentModel]] = None


@router.post("/{session_id}/message")
def add_chat_message(session_id: str, request: ChatMessageRequest):
    return ChatManager.add_message(
        session_id,
        request.content.strip(),
        request.files,
        request.calendars,
        tool_names=request.tools,
        ask_tools=request.ask,
        attachments=[item.dict() for item in request.attachments or []],
        plan_mode=request.plan,
        effort=request.effort,
    )
