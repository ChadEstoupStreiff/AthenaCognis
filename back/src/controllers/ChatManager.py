import json
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import date, datetime
from typing import Dict, List, Optional, Set, Tuple

from fastapi import HTTPException
from sqlalchemy.exc import SQLAlchemyError

from controllers.assistant.approval import ApprovalError, ApprovalGate
from controllers.assistant.catalog import available_tools, select_tools, tools_prompt
from controllers.assistant.chat_context import ChatContext
from controllers.assistant.chat_title import refresh_title
from controllers.assistant.config import load_config
from controllers.assistant.context_items import parse_attachments, render_attachment
from controllers.assistant.custom_instructions import (
    custom_instructions,
    with_custom_instructions,
)
from controllers.assistant.generation_stats import GenerationMeter, GenerationStats
from controllers.assistant.loop import LoopHooks, LoopResult, Message, run_tool_loop
from controllers.assistant.protocol import strip_tool_blocks, visible_text
from controllers.assistant.registry import Tool, ToolOutcome
from db import ChatMessage, ChatSession, get_db
from tools.ai import (
    ModelNotSelectedError,
    ProviderNotFoundError,
    get_model_context_tokens,
    provider_label,
    provider_supports_vision,
    request_chat_llm,
)
from tools.prompts import get_prompt
from tools.token_count import count_tokens
from tools.token_limit import SETTING_SUFFIX as TOKEN_LIMIT_SUFFIX
from tools.token_limit import TokenLimitError, capped_budget
from utils import guess_mime, read_content
from views.settings import get_setting

SENDER_MAX_LENGTH = 255
ROUTING_MAX_LENGTH = 255
Routing = Tuple[str, str]
PERSIST_ERROR_MESSAGE = "The answer could not be saved. Check the server logs for details."


def read_calendar(event: Dict[str, str]):
    return f"""Title: {event['title']}
Project: {event['project']}
Date: {event['date']}
Time Spent: {event['time_spent']}
Description: {event['description']}
Location: {event['location']}
Attendees: {event['attendees']}
"""


def _extract_file_paths(raw_files):
    """files is either a list of plain paths (legacy) or {"path", "source"} dicts (with provenance)."""
    return [f["path"] if isinstance(f, dict) else f for f in (raw_files or [])]


class SessionRun:
    def __init__(
        self,
        tool_names: Optional[List[str]] = None,
        ask_tools: Optional[List[str]] = None,
    ) -> None:
        """
        Track one running generation

        Args:
            tool_names (Optional[List[str]]): tools picked for this message, None for all allowed
            ask_tools (Optional[List[str]]): tools whose calls wait for the user's approval
        Returns:
            None
        """
        self.buffer = ""
        self.cancel_event = threading.Event()
        self.lock = threading.Lock()
        self.tool_names = tool_names
        self.ask_tools = set(ask_tools or [])
        self.gate = ApprovalGate()
        self.outcomes: List[ToolOutcome] = []
        self.meter = GenerationMeter()

    def start_round(self) -> None:
        """
        Clear the streamed text before a new model call (tool rounds replace it)

        Returns:
            None
        """
        with self.lock:
            self.buffer = ""

    def append(self, text: str) -> None:
        """
        Add streamed text

        Args:
            text (str): chunk
        Returns:
            None
        """
        self.meter.chunk()
        with self.lock:
            self.buffer += text

    def record(self, outcome: ToolOutcome) -> None:
        """
        Remember a finished tool call (shown while the answer is generated)

        Args:
            outcome (ToolOutcome): outcome
        Returns:
            None
        """
        with self.lock:
            self.outcomes.append(outcome)


def outcomes_json(outcomes: List[ToolOutcome]) -> Optional[str]:
    """
    Serialize tool outcomes for storage

    Args:
        outcomes (List[ToolOutcome]): outcomes
    Returns:
        Optional[str]: JSON list, None when no tool ran
    """
    return json.dumps([asdict(outcome) for outcome in outcomes], default=str) if outcomes else None


class ChatManager:
    _executor = None
    _executor_lock = threading.Lock()
    _sessions: Dict[str, SessionRun] = {}
    _titling: Set[str] = set()
    _sessions_lock = threading.Lock()

    @classmethod
    def _get_executor(cls):
        if cls._executor is None:
            with cls._executor_lock:
                if cls._executor is None:
                    size = get_setting("chat_max_concurrent_generations", 3) or 3
                    cls._executor = ThreadPoolExecutor(max_workers=size, thread_name_prefix="chat-gen")
        return cls._executor

    @staticmethod
    def _file_content_part(file, vision_ok):
        mime = guess_mime(file)
        if vision_ok and mime.startswith("image/"):
            return {"type": "image", "path": file}
        text = read_content(
            file, include_projects=True, include_note=True, include_summary=True, include_tags=True
        )
        return {"type": "text", "text": f"--- File: {file} ---\n{text or '[File could not be read]'}\n"}

    # MARK: Prompt building

    @classmethod
    def build_messages(cls, chat_id):
        """
        Build a structured, multi-turn, multimodal message list for the whole conversation,
        windowed to fit the configured model's context budget. Returns
        (messages, latest_files, latest_calendars).
        """
        history = cls.get_chat_messages(chat_id)
        if not history:
            return [], [], []

        ai_type, model = cls.session_routing(chat_id) or (get_setting("chat_type"), get_setting("chat_model"))
        vision_ok = provider_supports_vision(ai_type, model)

        system_text = with_custom_instructions(get_prompt("chat.system"), custom_instructions())

        turns = []
        for msg in history:
            files = _extract_file_paths(json.loads(msg["files"]) if msg["files"] else [])
            calendars = json.loads(msg["calendar"]) if msg["calendar"] else []
            role = "user" if msg["user"] == "user" else "assistant"

            parts = [cls._file_content_part(file, vision_ok) for file in files]
            parts += [
                {"type": "text", "text": render_attachment(attachment)}
                for attachment in parse_attachments(msg.get("attachments"))
            ]
            parts += [
                {"type": "text", "text": f"--- Calendar Event ---\n{read_calendar(event)}\n"}
                for event in calendars
            ]
            content = msg["content"] if role == "user" else strip_tool_blocks(msg["content"] or "")
            parts.append({"type": "text", "text": content})

            turns.append({"role": role, "content": parts})

        latest_files = _extract_file_paths(json.loads(history[-1]["files"]) if history[-1]["files"] else [])
        latest_calendars = json.loads(history[-1]["calendar"]) if history[-1]["calendar"] else []

        def turn_tokens(turn):
            return sum(
                count_tokens(part["text"]) if part["type"] == "text" else 300
                for part in turn["content"]
            )

        budget = capped_budget(
            int(get_model_context_tokens(ai_type, model) * 0.7),
            get_setting(f"chat{TOKEN_LIMIT_SUFFIX}"),
        )
        remaining = budget - count_tokens(system_text)

        kept = []
        for i, turn in enumerate(reversed(turns)):
            tokens = turn_tokens(turn)
            if i == 0 or tokens <= remaining:
                kept.insert(0, turn)
                remaining -= tokens
            else:
                break  # everything older than this is dropped too

        messages = [{"role": "system", "content": [{"type": "text", "text": system_text}]}] + kept
        return messages, latest_files, latest_calendars

    @staticmethod
    def _add_tools_prompt(messages: List[Message], tools: Dict[str, Tool], ask_tools: Set[str]) -> None:
        """
        Teach the available tools in the system message

        Args:
            messages (List[Message]): conversation, system message first (changed in place)
            tools (Dict[str, Tool]): available tools
            ask_tools (Set[str]): tools whose calls wait for approval
        Returns:
            None
        """
        if not tools:
            return
        system = messages[0]
        part = {"type": "text", "text": tools_prompt(tools, date.today(), ask_tools)}
        messages[0] = {"role": system["role"], "content": list(system["content"]) + [part]}

    @staticmethod
    def _answer(
        messages: List[Message], tools: Dict[str, Tool], session_run: SessionRun, routing: Optional[Routing]
    ) -> Tuple[str, LoopResult]:
        """
        Generate the answer, running tool rounds when tools are available

        Args:
            messages (List[Message]): conversation
            tools (Dict[str, Tool]): available tools (empty: one plain generation)
            session_run (SessionRun): streaming and cancellation state
            routing (Optional[Routing]): provider and model of the conversation, None for the settings
        Returns:
            Tuple[str, LoopResult]: sender label, answer and tool outcomes
        """
        sender = ""

        def generate(conversation: List[Message]) -> str:
            nonlocal sender
            session_run.meter.start_round()
            ai_type, model, text = request_chat_llm(
                "chat",
                conversation,
                stream_callback=session_run.append,
                cancel_event=session_run.cancel_event,
                routing=routing,
            )
            session_run.meter.end_round(str(text))
            sender = f"{provider_label(ai_type)} - {model}"
            return str(text)

        hooks = LoopHooks(
            generate=generate,
            on_round=session_run.start_round,
            on_outcome=session_run.record,
            cancelled=session_run.cancel_event.is_set,
        )
        if session_run.ask_tools:
            hooks.approve = session_run.gate.request
            hooks.asks = session_run.ask_tools.__contains__
        max_rounds = load_config().tools_max_rounds if tools else 0
        result = run_tool_loop(messages, tools, max_rounds, hooks)
        return sender, result

    @staticmethod
    def _sanitize_error(e: Exception) -> str:
        if isinstance(e, (ProviderNotFoundError, ModelNotSelectedError, TokenLimitError)):
            return str(e)
        text = str(e).lower()
        if "timeout" in text or isinstance(e, TimeoutError):
            return "The request to the language model timed out. Please try again."
        if "connection" in text or isinstance(e, ConnectionError):
            return "Could not connect to the configured AI provider. Check your network and provider settings."
        if text.startswith("unsupported"):
            return "The configured AI provider or model is not supported or is misconfigured."
        return "The AI provider returned an error while generating a response. Check the server logs for details."

    # MARK: Generation worker

    @classmethod
    def _run_generation(cls, chat_id: str) -> None:
        """
        Generate and store the answer of a session (runs in the worker pool)

        Args:
            chat_id (str): session id
        Returns:
            None
        """
        session_run = cls._sessions.get(chat_id)
        if session_run is None:
            return
        try:
            cls._generate(chat_id, session_run)
        except Exception as e:
            logging.error(f"CHAT >> Error generating response for session {chat_id}: {e}", exc_info=True)
            cls._finalize(chat_id, "system-error", cls._sanitize_error(e), None, None, outcomes_json(session_run.outcomes))

    @classmethod
    def _generate(cls, chat_id: str, session_run: SessionRun) -> None:
        """
        Build the prompt, answer (with tools) and store the result

        Args:
            chat_id (str): session id
            session_run (SessionRun): run state
        Returns:
            None
        """
        if session_run.cancel_event.is_set():
            cls._finalize(chat_id, "system-cancelled", "Generation cancelled by user.", None, None)
            return
        messages, files, calendars = cls.build_messages(chat_id)
        if not messages:
            cls._finalize(chat_id, "system-error", "No conversation context available.", None, None)
            return
        config = load_config()
        context = ChatContext(chat_id, cls.get_chat_messages(chat_id))
        tools = select_tools(available_tools(config, context), session_run.tool_names)
        cls._add_tools_prompt(messages, tools, session_run.ask_tools)
        sender, result = cls._answer(messages, tools, session_run, cls.session_routing(chat_id))
        persisted_files = (
            [{"path": f, "source": "manual"} for f in files]
            + context.persisted_files()
        )
        context.apply_removals()
        stored = (persisted_files, calendars, outcomes_json(result.outcomes), context.persisted_attachments())
        if session_run.cancel_event.is_set():
            cls._finalize(chat_id, "system-cancelled", "Generation cancelled by user.", *stored)
            return
        cls._finalize_and_title(chat_id, sender, result.answer, stored, session_run.meter.stats())

    @classmethod
    def _finalize_and_title(
        cls, chat_id: str, sender: str, answer: str, stored: Tuple, stats: GenerationStats
    ) -> None:
        """
        Store the answer, then let the AI (re)name the conversation (polled as "titling" meanwhile)

        Args:
            chat_id (str): session id
            sender (str): sender label
            answer (str): answer text
            stored (Tuple): files, calendars, tool outcomes JSON and attachments, as _finalize takes them
            stats (GenerationStats): speed and duration of the answer
        Returns:
            None
        """
        # Marked before the run is released so pollers never see a gap between answer and title.
        with cls._sessions_lock:
            cls._titling.add(chat_id)
        try:
            cls._finalize(chat_id, sender, answer, *stored, stats=stats)
            refresh_title(chat_id, cls.get_chat_messages(chat_id))
        finally:
            with cls._sessions_lock:
                cls._titling.discard(chat_id)

    @classmethod
    def _finalize(
        cls,
        chat_id: str,
        user: str,
        content: str,
        files: Optional[List[Dict[str, str]]],
        calendars: Optional[List[Dict[str, str]]],
        tools: Optional[str] = None,
        attachments: Optional[List[Dict[str, str]]] = None,
        stats: Optional[GenerationStats] = None,
    ) -> None:
        """
        Store the answer (or error) of a run and release the session

        Args:
            chat_id (str): session id
            user (str): sender label, or "system-error" / "system-cancelled"
            content (str): message text
            files (Optional[List[Dict[str, str]]]): attached and retrieved files
            calendars (Optional[List[Dict[str, str]]]): attached events
            tools (Optional[str]): tool outcomes as JSON
            attachments (Optional[List[Dict[str, str]]]): items the assistant added to the context
            stats (Optional[GenerationStats]): speed and duration, None for errors and cancellations
        Returns:
            None
        """
        stored = cls._store(chat_id, user, content, files, calendars, tools, attachments, stats)
        if not stored:
            cls._store(chat_id, "system-error", PERSIST_ERROR_MESSAGE, None, None, None)

        with cls._sessions_lock:
            cls._sessions.pop(chat_id, None)

    @staticmethod
    def _store(
        chat_id: str,
        user: str,
        content: str,
        files: Optional[List[Dict[str, str]]],
        calendars: Optional[List[Dict[str, str]]],
        tools: Optional[str],
        attachments: Optional[List[Dict[str, str]]] = None,
        stats: Optional[GenerationStats] = None,
    ) -> bool:
        """
        Insert one message of a session

        Args:
            chat_id (str): session id
            user (str): sender label
            content (str): message text
            files (Optional[List[Dict[str, str]]]): attached and retrieved files
            calendars (Optional[List[Dict[str, str]]]): attached events
            tools (Optional[str]): tool outcomes as JSON
            attachments (Optional[List[Dict[str, str]]]): attached items
            stats (Optional[GenerationStats]): speed and duration of an answer
        Returns:
            bool: True when stored
        """
        db = get_db()
        try:
            db.add(
                ChatMessage(
                    session_id=chat_id,
                    user=user[:SENDER_MAX_LENGTH],
                    content=content,
                    files=json.dumps(files) if files else None,
                    calendar=json.dumps(calendars) if calendars else None,
                    tools=tools,
                    attachments=json.dumps(attachments) if attachments else None,
                    output_tokens=stats.output_tokens if stats else None,
                    generation_seconds=stats.generation_seconds if stats else None,
                    total_seconds=stats.total_seconds if stats else None,
                    date=datetime.now(),
                )
            )
            db.commit()
            return True
        except SQLAlchemyError:
            db.rollback()
            logging.exception(f"CHAT >> Error persisting result for session {chat_id}")
            return False
        finally:
            db.close()

    # MARK: Public API

    @classmethod
    def is_running(cls, chat_id):
        with cls._sessions_lock:
            session_run = cls._sessions.get(chat_id)
            titling = chat_id in cls._titling
        if session_run is None:
            return {"state": "titling" if titling else "not_running"}
        with session_run.lock:
            return {
                "state": "running",
                "answer": visible_text(session_run.buffer),
                "tools": [asdict(outcome) for outcome in session_run.outcomes],
                "pending": session_run.gate.pending(),
            }

    @classmethod
    def cancel(cls, chat_id):
        with cls._sessions_lock:
            session_run = cls._sessions.get(chat_id)
        if session_run is None:
            raise HTTPException(status_code=404, detail="No generation is currently running for this chat session")
        session_run.cancel_event.set()
        session_run.gate.abort()
        return {"message": "Cancellation requested"}

    @classmethod
    def approve(cls, chat_id: str, decisions: List[bool], auto_approve_rest: bool = False) -> Dict[str, str]:
        """
        Answer the tool calls a running answer is waiting on (ask-first mode)

        Args:
            chat_id (str): session id
            decisions (List[bool]): approval per pending call, in order
            auto_approve_rest (bool): run every later call of this answer without asking
        Returns:
            Dict[str, str]: confirmation
        Raises:
            HTTPException: 404 when nothing runs, 409 when nothing waits or the count differs
        """
        with cls._sessions_lock:
            session_run = cls._sessions.get(chat_id)
        if session_run is None:
            raise HTTPException(status_code=404, detail="No generation is currently running for this chat session")
        try:
            session_run.gate.decide(decisions, auto_approve_rest)
        except ApprovalError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        return {"message": "Decision recorded"}

    @staticmethod
    def session_routing(chat_id: str) -> Optional[Routing]:
        """
        Read the provider and model chosen for a conversation

        Args:
            chat_id (str): session id
        Returns:
            Optional[Routing]: provider and model, None when it follows the settings
        """
        db = get_db()
        try:
            session = db.query(ChatSession).filter(ChatSession.id == chat_id).first()
            if session is None or not session.ai_type or not session.model:
                return None
            return str(session.ai_type), str(session.model)
        finally:
            db.close()

    @staticmethod
    def set_routing(chat_id: str, routing: Optional[Routing]) -> Dict[str, Optional[str]]:
        """
        Choose the provider and model of a conversation

        Args:
            chat_id (str): session id
            routing (Optional[Routing]): provider and model, None to follow the settings again
        Returns:
            Dict[str, Optional[str]]: stored provider and model
        Raises:
            HTTPException: 400 when a value is empty or too long, 404 when the session does not exist
        """
        if routing is not None:
            routing = (routing[0].strip(), routing[1].strip())
            if not all(0 < len(value) <= ROUTING_MAX_LENGTH for value in routing):
                raise HTTPException(status_code=400, detail="Provider and model must both be set.")
        db = get_db()
        try:
            session = db.query(ChatSession).filter(ChatSession.id == chat_id).first()
            if session is None:
                raise HTTPException(status_code=404, detail="Chat session not found")
            session.ai_type, session.model = routing or (None, None)
            db.commit()
            return {"ai_type": session.ai_type, "model": session.model}
        finally:
            db.close()

    @classmethod
    def list_chats(cls):
        db = get_db()
        try:
            sessions = [s.__dict__ for s in db.query(ChatSession).all()]
            sessions.sort(key=lambda x: x["date"], reverse=True)
            return sessions
        except Exception as e:
            logging.error(f"Error listing chat sessions: {str(e)}")
            raise HTTPException(status_code=500, detail="Internal Server Error")
        finally:
            db.close()

    @classmethod
    def create_chat(cls, title: str):
        db = get_db()
        try:
            new_session = ChatSession(title=title, date=datetime.now())
            db.add(new_session)
            db.commit()
            return {"id": new_session.id, "title": new_session.title}
        except Exception as e:
            logging.error(f"Error creating chat session: {str(e)}")
            raise HTTPException(status_code=500, detail="Internal Server Error")
        finally:
            db.close()

    @classmethod
    def edit_chat(cls, session_id: str, title: str, description: str):
        db = get_db()
        try:
            session = db.query(ChatSession).filter(ChatSession.id == session_id).first()
            if not session:
                raise HTTPException(status_code=404, detail="Chat session not found")
            if (title, description or "") != (session.title, session.description or ""):
                session.auto_title = False
            session.title = title
            session.description = description
            db.commit()
            return {"id": session.id, "title": session.title}
        except Exception as e:
            logging.error(f"Error editing chat session: {str(e)}")
            raise HTTPException(status_code=500, detail="Internal Server Error")
        finally:
            db.close()

    @classmethod
    def get_chat_info(cls, session_id: str):
        db = get_db()
        try:
            session = db.query(ChatSession).filter(ChatSession.id == session_id).first()
            if not session:
                raise HTTPException(status_code=404, detail="Chat session not found")
            return session.__dict__
        except Exception as e:
            logging.error(f"Error retrieving chat info: {str(e)}")
            raise HTTPException(status_code=500, detail="Internal Server Error")
        finally:
            db.close()

    @classmethod
    def get_chat_messages(cls, session_id: str):
        db = get_db()
        try:
            messages = [
                m.__dict__
                for m in (
                    db.query(ChatMessage)
                    .filter(ChatMessage.session_id == session_id)
                    .all()
                )
            ]
            messages.sort(key=lambda x: x["date"])
            return messages
        except Exception as e:
            logging.error(f"Error retrieving chat messages: {str(e)}")
            raise HTTPException(status_code=500, detail="Internal Server Error")
        finally:
            db.close()

    @classmethod
    def add_message(
        cls,
        session_id: str,
        content: str,
        files=None,
        calendar=None,
        tool_names: Optional[List[str]] = None,
        ask_tools: Optional[List[str]] = None,
        attachments: Optional[List[Dict[str, str]]] = None,
    ):
        with cls._sessions_lock:
            if session_id in cls._sessions:
                raise HTTPException(status_code=400, detail="Chat session is currently running")
            cls._sessions[session_id] = SessionRun(tool_names=tool_names, ask_tools=ask_tools)

        db = get_db()
        try:
            new_message = ChatMessage(
                session_id=session_id,
                user="user",
                content=content,
                files=json.dumps(files) if files else None,
                calendar=json.dumps(calendar) if calendar else None,
                attachments=json.dumps(attachments) if attachments else None,
                date=datetime.now(),
            )
            db.add(new_message)
            db.commit()
            db.refresh(new_message)
            result = new_message.__dict__
        except Exception as e:
            with cls._sessions_lock:
                cls._sessions.pop(session_id, None)
            logging.error(f"Error adding chat message: {str(e)}")
            raise HTTPException(status_code=500, detail="Internal Server Error")
        finally:
            db.close()

        cls._get_executor().submit(cls._run_generation, session_id)
        return result

    @classmethod
    def regenerate(
        cls,
        session_id: str,
        tool_names: Optional[List[str]] = None,
        ask_tools: Optional[List[str]] = None,
    ) -> Dict[str, str]:
        """
        Answer the conversation again without adding a message (retry after an error or a lost answer)

        Args:
            session_id (str): session id
            tool_names (Optional[List[str]]): tools picked, None for all allowed
            ask_tools (Optional[List[str]]): tools whose calls wait for approval
        Returns:
            Dict[str, str]: confirmation
        Raises:
            HTTPException: 400 when an answer is already running, 409 when the last message is not the user's
        """
        history = cls.get_chat_messages(session_id)
        if not history or history[-1]["user"] != "user":
            raise HTTPException(status_code=409, detail="The last message is not a question to answer.")
        with cls._sessions_lock:
            if session_id in cls._sessions:
                raise HTTPException(status_code=400, detail="Chat session is currently running")
            cls._sessions[session_id] = SessionRun(tool_names=tool_names, ask_tools=ask_tools)
        cls._get_executor().submit(cls._run_generation, session_id)
        return {"message": "Generation started"}

    @classmethod
    def delete(cls, session_id: str):
        db = get_db()
        try:
            db.query(ChatSession).filter(ChatSession.id == session_id).delete()
            db.commit()
        except Exception as e:
            logging.error(f"Error deleting chat session: {str(e)}")
            raise HTTPException(status_code=500, detail="Internal Server Error")
        finally:
            db.close()
