import json
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Dict, List, Optional, Set, Tuple

from fastapi import HTTPException
from sqlalchemy.exc import SQLAlchemyError

from controllers.assistant.approval import ApprovalError, ApprovalGate, ArgumentValue, Decision
from controllers.assistant.catalog import available_tools, select_tools
from controllers.assistant.chat_context import ChatContext
from controllers.assistant.item_tools import READ_TOOL_NAME
from controllers.assistant.chat_title import refresh_title
from controllers.assistant.config import load_config
from controllers.assistant.context_items import Attachment, parse_attachments, reference_lines, render_attachment
from controllers.assistant.custom_instructions import (
    custom_instructions,
    with_custom_instructions,
)
from controllers.assistant.generation_stats import GenerationMeter, GenerationStats, budget_check, stats_columns
from controllers.assistant.history_window import (
    SUMMARY_RESERVE_TOKENS,
    ContextUsage,
    StoredSummary,
    first_kept,
    summary_cutoff,
    summary_part,
    summary_prompt,
    summary_tokens,
)
from controllers.assistant.loop import LoopHooks, LoopResult, Message, run_tool_loop
from controllers.assistant.model_call import ModelCaller, with_system_part
from controllers.assistant.plan import PlanBoard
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
from tools.reasoning_effort import clean_effort
from tools.token_limit import TokenLimitError, capped_budget, image_tokens
from utils import guess_mime, read_content
from views.settings import get_setting

SENDER_MAX_LENGTH = 255
ROUTING_MAX_LENGTH = 255
Routing = Tuple[str, str]
# What a run stores besides its text: files, calendars, tool outcomes JSON, attachments.
StoredParts = Tuple[
    Optional[List[Dict[str, str]]], Optional[List[Dict[str, str]]], Optional[str], Optional[List[Dict[str, str]]]
]
PERSIST_ERROR_MESSAGE = "The answer could not be saved. Check the server logs for details."
PLAN_PROMPT_KEY = "chat.plan"
EFFORT_SETTING = "chat_thinking_effort"
SELF_CHECK_PROMPT_KEY = "chat.self_check"
# Share of the model's context window the conversation may fill (the rest is left for the answer).
BUDGET_SHARE = 0.7


@dataclass(frozen=True)
class PromptWindow:
    """Messages to send, attachments of the latest message, and how full the model's context is."""

    messages: List[Dict[str, object]]
    latest_files: List[str]
    latest_calendars: List[Dict[str, object]]
    usage: ContextUsage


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
        plan_mode: bool = False,
        effort: Optional[str] = None,
    ) -> None:
        """
        Track one running generation

        Args:
            tool_names (Optional[List[str]]): tools picked for this message, None for all allowed
            ask_tools (Optional[List[str]]): tools whose calls wait for the user's approval
            plan_mode (bool): the assistant proposes a plan, reviewed by the user, before acting
            effort (Optional[str]): thinking effort, None for the Assistant setting
        Returns:
            None
        """
        # Asked thinking effort, None for the Assistant setting (read when the answer starts).
        self.effort = effort
        self.buffer = ""
        self.cancel_event = threading.Event()
        self.lock = threading.Lock()
        self.tool_names = tool_names
        self.ask_tools = set(ask_tools or [])
        self.gate = ApprovalGate()
        self.outcomes: List[ToolOutcome] = []
        self.meter = GenerationMeter()
        # Model round running now (1-based) and the most rounds allowed (0: no limit).
        self.round = 0
        self.max_rounds = 0
        self.plan = PlanBoard() if plan_mode else None
        # What the model said between tool calls and its reasoning, shown in the Thinking box.
        self.thinking = ""
        # "working", or "checking" while the model reviews its answer.
        self.phase = "working"

    def set_phase(self, phase: str) -> None:
        """
        Record what the answer is doing

        Args:
            phase (str): "working" or "checking"
        Returns:
            None
        """
        with self.lock:
            self.phase = phase

    def plan_json(self) -> Optional[str]:
        """
        Plan of the answer for storage

        Returns:
            Optional[str]: JSON list of steps, None without a plan
        """
        steps = self.plan.view() if self.plan is not None else []
        return json.dumps(steps) if steps else None

    def set_round(self, number: int, limit: int) -> None:
        """
        Record which model round runs

        Args:
            number (int): round number (1-based)
            limit (int): most rounds allowed
        Returns:
            None
        """
        with self.lock:
            self.round = number
            self.max_rounds = limit

    def start_round(self) -> None:
        """
        Move what the model said in the last round to the Thinking box, then clear the streamed text

        Returns:
            None
        """
        with self.lock:
            narration = visible_text(self.buffer).strip()
            # A reviewed answer is not thinking: it is the answer being checked.
            if narration and self.phase != "checking":
                self.thinking += f"{narration}\n\n"
            self.buffer = ""

    def append_thinking(self, text: str) -> None:
        """
        Add reasoning the model streams apart from its answer

        Args:
            text (str): reasoning chunk
        Returns:
            None
        """
        with self.lock:
            self.thinking += text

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
    def _attachment_parts(
        cls, files: List[str], attachments: List[Attachment], vision_ok: bool, references: bool
    ) -> List[Dict[str, object]]:
        """
        Prompt parts of a message's attached files and items

        Args:
            files (List[str]): attached file paths
            attachments (List[Attachment]): attached tasks, mail, people, projects
            vision_ok (bool): the model reads images
            references (bool): list them by reference (the model reads them with read_item)
        Returns:
            List[Dict[str, object]]: parts (images stay inline when the model reads them)
        """
        if not references:
            content = [cls._file_content_part(file, vision_ok) for file in files]
            return content + [{"type": "text", "text": render_attachment(item)} for item in attachments]
        images = [file for file in files if vision_ok and guess_mime(file).startswith("image/")]
        parts: List[Dict[str, object]] = [{"type": "image", "path": file} for file in images]
        listed = reference_lines([file for file in files if file not in images], attachments)
        return parts + ([{"type": "text", "text": listed}] if listed else [])

    @classmethod
    def _turn(cls, msg: Dict[str, object], vision_ok: bool, references: bool) -> Dict[str, object]:
        """
        Prompt message of one stored message: its attachments, events, then its text

        Args:
            msg (Dict[str, object]): stored message
            vision_ok (bool): the model reads images
            references (bool): list attachments by reference (the model reads them with read_item)
        Returns:
            Dict[str, object]: prompt message
        """
        files = _extract_file_paths(json.loads(str(msg["files"])) if msg["files"] else [])
        calendars = json.loads(str(msg["calendar"])) if msg["calendar"] else []
        role = "user" if msg["user"] == "user" else "assistant"
        parts = cls._attachment_parts(files, parse_attachments(msg.get("attachments")), vision_ok, references)  # type: ignore[arg-type]
        parts += [{"type": "text", "text": f"--- Calendar Event ---\n{read_calendar(event)}\n"} for event in calendars]
        content = str(msg["content"]) if role == "user" else strip_tool_blocks(str(msg["content"] or ""))
        parts.append({"type": "text", "text": content})
        return {"role": role, "content": parts}

    @staticmethod
    def _turn_tokens(turn: Dict[str, object], ai_type: str) -> int:
        """
        Tokens of one prompt message (images counted for the provider)

        Args:
            turn (Dict[str, object]): prompt message
            ai_type (str): provider value
        Returns:
            int: tokens
        """
        parts: List[Dict[str, str]] = turn["content"]  # type: ignore[assignment]
        total = 0
        for part in parts:
            total += count_tokens(part["text"]) if part["type"] == "text" else image_tokens(part["path"], ai_type)
        return total

    @classmethod
    def build_messages(cls, chat_id, references: bool = False):
        """
        Build a structured, multi-turn, multimodal message list for the whole conversation,
        windowed to fit the configured model's context budget (older messages summarized). Returns
        (messages, latest_files, latest_calendars).

        references: list attachments by reference instead of their content (the model reads them with
        read_item).
        """
        window = cls.prompt_window(chat_id, references, summarize=True)
        return window.messages, window.latest_files, window.latest_calendars

    @classmethod
    def prompt_window(cls, chat_id: str, references: bool = False, summarize: bool = False) -> PromptWindow:
        """
        Fit the conversation in the model's context: newest messages first, a summary of the older ones

        Args:
            chat_id (str): session id
            references (bool): list attachments by reference (the model reads them with read_item)
            summarize (bool): extend the stored summary when older messages are not covered (one model call)
        Returns:
            PromptWindow: messages to send, latest attachments and how full the context is
        """
        history = cls.get_chat_messages(chat_id)
        routing = cls.session_routing(chat_id)
        ai_type, model = routing or (get_setting("chat_type"), get_setting("chat_model"))
        system_text = with_custom_instructions(get_prompt("chat.system"), custom_instructions())
        window_tokens = get_model_context_tokens(ai_type, model)
        budget = capped_budget(int(window_tokens * BUDGET_SHARE), get_setting(f"chat{TOKEN_LIMIT_SUFFIX}"))
        if not history:
            usage = ContextUsage(count_tokens(system_text), budget, window_tokens, 0, 0, 0)
            return PromptWindow([], [], [], usage)
        vision_ok = provider_supports_vision(ai_type, model)
        turns = [cls._turn(msg, vision_ok, references) for msg in history]
        tokens = [cls._turn_tokens(turn, ai_type) for turn in turns]
        remaining = budget - count_tokens(system_text)
        start = first_kept(tokens, remaining)
        if start > 0:
            start = first_kept(tokens, remaining - SUMMARY_RESERVE_TOKENS)
        summary = cls._stored_summary(chat_id, history)
        covered = summary.covered if summary is not None else 0
        if summarize and start > covered:
            summary = cls._extend_summary(chat_id, summary, history, summary_cutoff(start, len(history)), routing) or summary
            covered = summary.covered if summary is not None else 0
        first = max(start, covered)
        system_parts: List[Dict[str, object]] = [{"type": "text", "text": system_text}]
        if summary is not None:
            system_parts.append(summary_part(summary))
        used = count_tokens(system_text) + summary_tokens(summary) + sum(tokens[first:])
        usage = ContextUsage(used, budget, window_tokens, len(history), covered, max(0, start - covered))
        messages: List[Dict[str, object]] = [{"role": "system", "content": system_parts}, *turns[first:]]
        latest = history[-1]
        latest_files = _extract_file_paths(json.loads(latest["files"]) if latest["files"] else [])
        latest_calendars = json.loads(latest["calendar"]) if latest["calendar"] else []
        return PromptWindow(messages, latest_files, latest_calendars, usage)

    @staticmethod
    def _stored_summary(chat_id: str, history: List[Dict[str, object]]) -> Optional[StoredSummary]:
        """
        Summary stored on a conversation, with how many first messages it covers

        Args:
            chat_id (str): session id
            history (List[Dict[str, object]]): stored messages, oldest first
        Returns:
            Optional[StoredSummary]: summary, None when there is none or its last message is gone
        """
        with get_db() as db:
            session = db.get(ChatSession, chat_id)
            text = session.history_summary if session is not None else None
            until = session.summary_until if session is not None else None
        ids = [message["id"] for message in history]
        if not text or until not in ids:
            return None
        return StoredSummary(str(text), ids.index(until) + 1)

    @staticmethod
    def _extend_summary(
        chat_id: str,
        previous: Optional[StoredSummary],
        history: List[Dict[str, object]],
        cutoff: int,
        routing: Optional[Routing],
    ) -> Optional[StoredSummary]:
        """
        Summarize the first `cutoff` messages (extending the previous summary) and store it

        Args:
            chat_id (str): session id
            previous (Optional[StoredSummary]): current summary
            history (List[Dict[str, object]]): stored messages, oldest first
            cutoff (int): messages the new summary covers
            routing (Optional[Routing]): provider and model of the conversation
        Returns:
            Optional[StoredSummary]: new summary, None when the model call failed
        """
        added = history[previous.covered if previous is not None else 0 : cutoff]
        prompt = summary_prompt(previous, added)
        try:
            _ai_type, _model, text = request_chat_llm(
                "chat", [{"role": "user", "content": [{"type": "text", "text": prompt}]}], routing=routing
            )
        except Exception:  # noqa: BLE001 - any provider failure: answer without the new summary
            logging.exception(f"CHAT >> Could not summarize the older messages of {chat_id}")
            return None
        summary = StoredSummary(str(text).strip(), cutoff)
        with get_db() as db:
            session = db.get(ChatSession, chat_id)
            if session is not None:
                session.history_summary = summary.text
                session.summary_until = str(history[cutoff - 1]["id"])
                db.commit()
        return summary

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
        caller = ModelCaller(
            tools,
            session_run.ask_tools,
            routing,
            session_run.meter,
            session_run.append,
            session_run.cancel_event,
            session_run.append_thinking,
            clean_effort(session_run.effort if session_run.effort is not None else get_setting(EFFORT_SETTING)),
        )
        hooks = LoopHooks(
            generate=caller,
            on_round=session_run.start_round,
            on_round_number=session_run.set_round,
            on_outcome=session_run.record,
            cancelled=session_run.cancel_event.is_set,
        )
        config = load_config()
        hooks.approve = session_run.gate.request
        hooks.asks = session_run.ask_tools.__contains__
        hooks.stop_reason = budget_check(session_run.meter, config.answer_token_budget, config.answer_minutes)
        if config.self_check:
            hooks.review_prompt = get_prompt(SELF_CHECK_PROMPT_KEY)
            hooks.on_review = lambda: session_run.set_phase("checking")
        result = run_tool_loop(caller.prepare(messages), tools, None if tools else 0, hooks)
        return caller.sender, result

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
        config = load_config()
        context = ChatContext(chat_id, cls.get_chat_messages(chat_id))
        tools = select_tools(available_tools(config, context), session_run.tool_names)
        messages, files, calendars = cls.build_messages(chat_id, references=READ_TOOL_NAME in tools)
        if not messages:
            cls._finalize(chat_id, "system-error", "No conversation context available.", None, None)
            return
        if session_run.plan is not None:
            tools = {**tools, **{tool.name: tool for tool in session_run.plan.tools()}}
            messages = with_system_part(messages, get_prompt(PLAN_PROMPT_KEY))
        sender, result = cls._answer(messages, tools, session_run, cls.session_routing(chat_id))
        persisted_files = (
            [{"path": f, "source": "manual"} for f in files]
            + context.persisted_files()
        )
        context.apply_removals()
        stored = (persisted_files, calendars, outcomes_json(result.outcomes), context.persisted_attachments())
        if session_run.cancel_event.is_set():
            cls._finalize(
                chat_id, "system-cancelled", "Generation cancelled by user.", *stored,
                stats=session_run.meter.stats(), plan=session_run.plan_json(),
                thinking=session_run.thinking.strip() or None,
            )
            return
        cls._finalize_and_title(
            chat_id,
            sender,
            result.answer,
            stored,
            session_run.meter.stats(),
            exhausted=result.exhausted,
            plan=session_run.plan_json(),
            thinking=session_run.thinking.strip() or None,
        )

    @classmethod
    def _finalize_and_title(
        cls,
        chat_id: str,
        sender: str,
        answer: str,
        stored: StoredParts,
        stats: GenerationStats,
        exhausted: bool = False,
        plan: Optional[str] = None,
        thinking: Optional[str] = None,
    ) -> None:
        """
        Store the answer, then let the AI (re)name the conversation (polled as "titling" meanwhile)

        Args:
            chat_id (str): session id
            sender (str): sender label
            answer (str): answer text
            stored (Tuple): files, calendars, tool outcomes JSON and attachments, as _finalize takes them
            stats (GenerationStats): speed and duration of the answer
            exhausted (bool): the answer stopped early (budget, repeated calls)
            plan (Optional[str]): plan of the answer as JSON
            thinking (Optional[str]): what the model said between tool calls and its reasoning
        Returns:
            None
        """
        # Marked before the run is released so pollers never see a gap between answer and title.
        with cls._sessions_lock:
            cls._titling.add(chat_id)
        try:
            cls._finalize(chat_id, sender, answer, *stored, stats=stats, exhausted=exhausted, plan=plan, thinking=thinking)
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
        exhausted: bool = False,
        plan: Optional[str] = None,
        thinking: Optional[str] = None,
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
            stats (Optional[GenerationStats]): speed, duration and token use, None for errors
            exhausted (bool): the answer stopped early (budget, repeated calls)
            plan (Optional[str]): plan of the answer as JSON
            thinking (Optional[str]): what the model said between tool calls and its reasoning
        Returns:
            None
        """
        stored = cls._store(
            chat_id, user, content, files, calendars, tools, attachments, stats, exhausted, plan, thinking
        )
        if not stored and (tools or thinking):
            # Keep the answer itself when its trace or reasoning could not be saved.
            logging.warning(f"CHAT >> Saving the answer of {chat_id} without its tool trace and thinking")
            stored = cls._store(chat_id, user, content, files, calendars, None, attachments, stats, exhausted, plan)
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
        exhausted: bool = False,
        plan: Optional[str] = None,
        thinking: Optional[str] = None,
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
            stats (Optional[GenerationStats]): speed, duration and token use of an answer
            exhausted (bool): the answer stopped early (budget, repeated calls)
            plan (Optional[str]): plan of the answer as JSON
            thinking (Optional[str]): what the model said between tool calls and its reasoning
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
                    **stats_columns(stats),
                    rounds_exhausted=True if exhausted else None,
                    plan=plan,
                    thinking=thinking,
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
                "round": session_run.round,
                "max_rounds": session_run.max_rounds,
                "phase": session_run.phase,
                "plan": session_run.plan.view() if session_run.plan is not None else [],
                "thinking": session_run.thinking,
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
    def approve(
        cls,
        chat_id: str,
        decisions: List[bool],
        auto_approve_rest: bool = False,
        edits: Optional[List[Optional[Dict[str, ArgumentValue]]]] = None,
    ) -> Dict[str, str]:
        """
        Answer the tool calls a running answer is waiting on (ask-first mode)

        Args:
            chat_id (str): session id
            decisions (List[bool]): approval per pending call, in order
            auto_approve_rest (bool): run every later call of this answer without asking
            edits (Optional[List[Optional[Dict[str, ArgumentValue]]]]): arguments edited by the user per call
                (None = as written)
        Returns:
            Dict[str, str]: confirmation
        Raises:
            HTTPException: 404 when nothing runs, 409 when nothing waits or the count differs,
                422 when edits do not match the decisions
        """
        with cls._sessions_lock:
            session_run = cls._sessions.get(chat_id)
        if session_run is None:
            raise HTTPException(status_code=404, detail="No generation is currently running for this chat session")
        if edits is not None and len(edits) != len(decisions):
            raise HTTPException(status_code=422, detail="Give one argument edit (or null) per decision.")
        arguments = edits if edits is not None else [None] * len(decisions)
        try:
            session_run.gate.decide(
                [Decision(approved, edit) for approved, edit in zip(decisions, arguments)], auto_approve_rest
            )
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
    def set_pinned(cls, session_id: str, pinned: bool) -> Dict[str, object]:
        """
        Pin a conversation on top of the list, or unpin it

        Args:
            session_id (str): session id
            pinned (bool): True to pin
        Returns:
            Dict[str, object]: session id and pinned state
        Raises:
            HTTPException: 404 when the session is unknown, 500 on a database error
        """
        db = get_db()
        try:
            updated = db.query(ChatSession).filter(ChatSession.id == session_id).update({ChatSession.pinned: pinned})
            if updated == 0:
                raise HTTPException(status_code=404, detail="Chat session not found")
            db.commit()
            return {"id": session_id, "pinned": pinned}
        except SQLAlchemyError as error:
            logging.error(f"Error pinning chat session: {error}")
            raise HTTPException(status_code=500, detail="Internal Server Error") from error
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
        plan_mode: bool = False,
        effort: Optional[str] = None,
    ):
        with cls._sessions_lock:
            if session_id in cls._sessions:
                raise HTTPException(status_code=400, detail="Chat session is currently running")
            cls._sessions[session_id] = SessionRun(tool_names, ask_tools, plan_mode, effort)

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
        plan_mode: bool = False,
        effort: Optional[str] = None,
    ) -> Dict[str, str]:
        """
        Answer the conversation again without adding a message (retry after an error or a lost answer)

        Args:
            session_id (str): session id
            tool_names (Optional[List[str]]): tools picked, None for all allowed
            ask_tools (Optional[List[str]]): tools whose calls wait for approval
            plan_mode (bool): the assistant proposes a plan, reviewed by the user, before acting
            effort (Optional[str]): thinking effort, None for the Assistant setting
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
            cls._sessions[session_id] = SessionRun(tool_names, ask_tools, plan_mode, effort)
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
