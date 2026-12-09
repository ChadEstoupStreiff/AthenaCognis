from dataclasses import asdict
from typing import Dict, List, Literal, Optional

from controllers.assistant.catalog import tool_summaries
from controllers.assistant.config import load_config
from controllers.assistant.context_items import ContextKind, search_items
from controllers.ChatManager import ChatManager
from controllers.rag_index import RagIndex
from fastapi import APIRouter
from pydantic import BaseModel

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
    Search tasks, mail, post-its, people or projects to attach to a message

    Args:
        kind (ContextKind): item kind
        query (Optional[str]): text to look for; empty lists recent or all items
    Returns:
        List[Dict[str, object]]: items (kind, ref, title, subtitle, date)
    """
    return [asdict(item) for item in search_items(kind, query)]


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


class ApprovalRequest(BaseModel):
    """Approval per pending tool call, in order."""

    approved: List[bool]
    # Run every later call of this answer without asking again.
    auto_approve_rest: bool = False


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
    return ChatManager.approve(session_id, request.approved, request.auto_approve_rest)


@router.get("/{session_id}/is_running")
def is_chat_running(session_id: str):
    return ChatManager.is_running(session_id)


@router.post("/{session_id}/cancel")
def cancel_chat(session_id: str):
    return ChatManager.cancel(session_id)


@router.post("/create")
def create_chat_session(title: str):
    return ChatManager.create_chat(title)


@router.put("/{session_id}/edit")
def edit_chat_session(session_id: str, title: str, description: str):
    return ChatManager.edit_chat(session_id, title, description)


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
    return ChatManager.regenerate(session_id, options.tools, options.ask)


class AttachmentModel(BaseModel):
    """Task, mail, person or project attached to a message."""

    kind: Literal["task", "mail", "contact", "project"]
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
    )
