"""
Model calls of one assistant answer: native tool calling when the provider takes it, else the text protocol.

A model that refuses tool definitions is remembered and asked with ```tool blocks from then on; the
system prompt is switched to the text protocol for that answer.
"""

from collections.abc import Callable, Collection
from datetime import date
from threading import Event
from typing import Optional

from controllers.assistant.catalog import tools_prompt
from controllers.assistant.generation_stats import GenerationMeter
from controllers.assistant.loop import Message
from controllers.assistant.protocol import ModelReply, ToolCall
from controllers.assistant.registry import Tool
from tools.ai import provider_label, read_routing
from tools.chat_turn import (
    ChatTurn,
    ToolSpec,
    ToolsUnsupportedError,
    remember_text_protocol,
    request_chat_turn,
    uses_text_protocol,
)
from tools.reasoning_effort import DEFAULT_EFFORT, ThinkingEffort
from views.settings import get_setting

CHAT_PREFIX = "chat"
NATIVE_TOOLS_SETTING = "chat_native_tools"
Routing = tuple[str, str]


def tool_specs(tools: dict[str, Tool]) -> list[ToolSpec]:
    """
    Declare tools for the provider's tool API

    Args:
        tools (dict[str, Tool]): available tools
    Returns:
        list[ToolSpec]: name, description and argument schema per tool
    """
    return [ToolSpec(tool.name, tool.description, tool.schema()) for tool in tools.values()]


def with_system_part(messages: list[Message], text: str) -> list[Message]:
    """
    Append a text part to the system message

    Args:
        messages (list[Message]): conversation, system message first
        text (str): text to add
    Returns:
        list[Message]: new list (the system message replaced, the others shared)
    """
    system = messages[0]
    content = list(system["content"])  # type: ignore[call-overload]
    return [{"role": system["role"], "content": [*content, {"type": "text", "text": text}]}, *messages[1:]]


def as_reply(turn: ChatTurn) -> str | ModelReply:
    """
    Hand a provider answer to the tool loop

    Args:
        turn (ChatTurn): provider answer
    Returns:
        str | ModelReply: text (calls written as blocks) or a reply with native calls
    """
    if turn.calls is None:
        return turn.text
    calls = [ToolCall(call.name, call.arguments, call.error, call.id, call.meta) for call in turn.calls]
    return ModelReply(turn.text, calls, turn.provider_content)


class ModelCaller:
    """Generation hook of the tool loop for one answer."""

    def __init__(
        self,
        tools: dict[str, Tool],
        ask: Collection[str],
        routing: Optional[Routing],
        meter: GenerationMeter,
        stream_callback: Callable[[str], None],
        cancel_event: Event,
        thinking_callback: Optional[Callable[[str], None]] = None,
        effort: ThinkingEffort = DEFAULT_EFFORT,
    ) -> None:
        """
        Pick the protocol for this answer

        Args:
            tools (dict[str, Tool]): available tools (empty: plain chat)
            ask (Collection[str]): tools whose calls wait for approval
            routing (Optional[Routing]): provider and model of the conversation, None for the settings
            meter (GenerationMeter): times each model round
            stream_callback (Callable[[str], None]): receives streamed text
            cancel_event (Event): stops the stream when set
            thinking_callback (Optional[Callable[[str], None]]): receives the model's reasoning
            effort (ThinkingEffort): thinking effort of this answer
        Returns:
            None
        """
        self.tools = tools
        self.ask = ask
        self.routing: Routing = routing or read_routing(CHAT_PREFIX)
        self.native = (
            bool(tools) and bool(get_setting(NATIVE_TOOLS_SETTING, True)) and not uses_text_protocol(*self.routing)
        )
        self.sender = ""
        self._meter = meter
        self._stream_callback = stream_callback
        self._cancel_event = cancel_event
        self._thinking_callback = thinking_callback
        self._effort = effort

    def prepare(self, messages: list[Message]) -> list[Message]:
        """
        Add the tools part of the system prompt for the current protocol

        Args:
            messages (list[Message]): conversation, system message first
        Returns:
            list[Message]: conversation to send
        """
        if not self.tools:
            return messages
        return with_system_part(messages, tools_prompt(self.tools, date.today(), self.ask, self.native))

    def __call__(self, conversation: list[Message]) -> str | ModelReply:
        """
        Ask the model once (falling back to the text protocol when it refuses tools)

        Args:
            conversation (list[Message]): conversation so far (its system message is replaced on fallback)
        Returns:
            str | ModelReply: model answer
        """
        self._meter.start_round()
        try:
            turn = self._request(conversation)
        except ToolsUnsupportedError:
            remember_text_protocol(*self.routing)
            self.native = False
            conversation[0] = self.prepare([self._base_system(conversation)])[0]
            turn = self._request(conversation)
        self._meter.end_round(turn.text)
        self.sender = f"{provider_label(turn.ai_type)} - {turn.model}"
        return as_reply(turn)

    def _request(self, conversation: list[Message]) -> ChatTurn:
        """
        Send one request with or without native tools

        Args:
            conversation (list[Message]): conversation
        Returns:
            ChatTurn: provider answer
        """
        return request_chat_turn(
            CHAT_PREFIX,
            conversation,
            tool_specs(self.tools) if self.native else None,
            stream_callback=self._stream_callback,
            thinking_callback=self._thinking_callback,
            effort=self._effort,
            cancel_event=self._cancel_event,
            routing=self.routing,
        )

    @staticmethod
    def _base_system(conversation: list[Message]) -> Message:
        """
        System message without its tools part (the last part added by prepare)

        Args:
            conversation (list[Message]): conversation, system message first
        Returns:
            Message: system message
        """
        system = conversation[0]
        content = list(system["content"])  # type: ignore[call-overload]
        return {"role": system["role"], "content": content[:-1]}
