"""
One chat request with native tool calling: provider message formats, streamed text and tool calls.

Messages use provider-neutral parts:
- {"type": "text", "text"} and {"type": "image", "path"} in any message;
- {"type": "tool_call", "id", "name", "arguments", "meta"} in assistant messages (a native call);
- {"type": "tool_result", "id", "name", "text", "ok"} in "tool" messages (its result).
Settings and HTTP go through `tools.ai` at call time, so tests patching that module apply here.
"""

import json
import logging
import uuid
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from threading import Event
from typing import Any, Optional

from tools import ai
from tools.custom_providers import is_custom_provider
from tools.provider_errors import provider_error
from tools.reasoning_effort import (
    DEFAULT_EFFORT,
    ThinkingEffort,
    claude_fields,
    gemini_fields,
    ollama_fields,
    openai_fields,
    refuses_effort,
)
from tools.thinking import ThinkSplitter
from tools.token_usage import (
    UsageMeter,
    read_claude_usage,
    read_gemini_usage,
    read_ollama_usage,
    read_openai_usage,
)

JsonDict = dict[str, Any]
Message = dict[str, Any]
StreamCallback = Optional[Callable[[str], None]]

MISTRAL_URL = "https://api.mistral.ai/v1/chat/completions"
CLAUDE_URL = "https://api.anthropic.com/v1/messages"
CLAUDE_VERSION = "2023-06-01"
CLAUDE_MAX_TOKENS = 16000
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:streamGenerateContent?alt=sse&key={key}"
DEFAULT_OLLAMA_SERVER = "http://ollama:11434"
OLLAMA_KEEP_TOKENS = 2048
DEFAULT_TIMEOUT_SECONDS = 300
SSE_PREFIX = "data: "
SSE_DONE = "[DONE]"
# Statuses and words of a refusal of the tool definitions (model without tool support).
TOOL_REFUSAL_STATUSES = (400, 404, 422)
TOOL_REFUSAL_WORDS = ("tool", "function")
CALL_ID_PREFIX = "call_"
CALL_ID_LENGTH = 9

logger = logging.getLogger(__name__)

# (provider, model) pairs that refused tool definitions: asked with the text protocol from then on.
_TEXT_PROTOCOL_MODELS: set[tuple[str, str]] = set()
# (provider, model) pairs that refused thinking or effort fields: asked with the provider default from then on.
_NO_EFFORT_MODELS: set[tuple[str, str]] = set()


class ToolsUnsupportedError(Exception):
    """Raised when the provider or model refuses tool definitions."""


class EffortUnsupportedError(Exception):
    """Raised when the provider or model refuses thinking or effort fields."""


@dataclass(frozen=True)
class NativeCall:
    """One tool call the model made through the provider's tool API."""

    id: str
    name: str
    arguments: JsonDict
    # Provider data to send back with the call (Gemini thought signature).
    meta: Optional[JsonDict] = None
    # Set when the arguments were not a JSON object.
    error: Optional[str] = None


@dataclass(frozen=True)
class ToolSpec:
    """A tool as declared to the provider: name, description and JSON schema of its arguments."""

    name: str
    description: str
    parameters: JsonDict


@dataclass(frozen=True)
class ChatTurn:
    """Answer of one request: provider, model, text and native tool calls (None when no tools were sent)."""

    ai_type: str
    model: str
    text: str
    calls: Optional[list[NativeCall]] = None
    # Claude: the answer's content blocks as returned (thinking with signatures, text, tool uses),
    # replayed unchanged in the next round of the same answer.
    provider_content: Optional[list[JsonDict]] = None
    # Reasoning the model streamed apart from the answer.
    thinking: str = ""
    # Prompt tokens (provider count, else the local estimate).
    input_tokens: int = 0
    # Output tokens the provider reported (thinking included), None when not reported.
    output_tokens: Optional[int] = None


@dataclass
class TurnRequest:
    """Everything one provider call needs."""

    setting_prefix: str
    ai_type: str
    model: str
    messages: list[Message]
    tools: Sequence[ToolSpec]
    timeout: float
    cancel_event: Optional[Event] = None
    meter: UsageMeter = field(default_factory=UsageMeter)
    effort: ThinkingEffort = DEFAULT_EFFORT
    # Set by the provider function when it added thinking or effort fields.
    effort_sent: bool = False
    # Claude content blocks of the answer, filled by claude_turn.
    provider_content: Optional[list[JsonDict]] = None

    def with_effort(self, fields: JsonDict) -> JsonDict:
        """
        Note that thinking or effort fields go into the payload

        Args:
            fields (JsonDict): fields for the request's effort
        Returns:
            JsonDict: the same fields
        """
        self.effort_sent = bool(fields)
        return fields

    def cancelled(self) -> bool:
        """
        Whether the user stopped the answer

        Returns:
            bool: True when cancelled
        """
        return self.cancel_event is not None and self.cancel_event.is_set()


class Collector:
    """Streamed text and tool calls of one answer."""

    def __init__(self, callback: StreamCallback, thinking_callback: StreamCallback = None) -> None:
        """
        Start empty

        Args:
            callback (StreamCallback): receives each answer text chunk
            thinking_callback (StreamCallback): receives each reasoning chunk
        Returns:
            None
        """
        self.text = ""
        self.thinking = ""
        self.calls: list[NativeCall] = []
        self._callback = callback
        self._thinking_callback = thinking_callback
        self._splitter = ThinkSplitter()

    def add_text(self, chunk: str) -> None:
        """
        Append streamed text (<think> blocks go to the reasoning)

        Args:
            chunk (str): text chunk
        Returns:
            None
        """
        if chunk:
            self._release(*self._splitter.feed(chunk))

    def add_thinking(self, chunk: str) -> None:
        """
        Append reasoning the provider streams apart from the answer

        Args:
            chunk (str): reasoning chunk
        Returns:
            None
        """
        if not chunk:
            return
        self.thinking += chunk
        if self._thinking_callback is not None:
            self._thinking_callback(chunk)

    def close(self) -> None:
        """
        Release text held back by a tag cut at the end of the stream

        Returns:
            None
        """
        self._release(*self._splitter.flush())

    def _release(self, answer: str, thought: str) -> None:
        """
        Hand split text to the answer and the reasoning

        Args:
            answer (str): answer text
            thought (str): reasoning text
        Returns:
            None
        """
        self.add_thinking(thought)
        if not answer:
            return
        self.text += answer
        if self._callback is not None:
            self._callback(answer)


def new_call_id() -> str:
    """
    Make an id for a call the provider gave none (Ollama, Gemini)

    Returns:
        str: short alphanumeric id
    """
    return f"{CALL_ID_PREFIX}{uuid.uuid4().hex[:CALL_ID_LENGTH]}"


def decoded_call(call_id: str, name: str, raw_arguments: object, meta: Optional[JsonDict] = None) -> NativeCall:
    """
    Build a call from arguments given as a JSON text or an object

    Args:
        call_id (str): call id
        name (str): tool name
        raw_arguments (object): JSON text, object or None
        meta (Optional[JsonDict]): provider data to send back
    Returns:
        NativeCall: call (with an error when the arguments are not an object)
    """
    arguments: object = raw_arguments
    if isinstance(raw_arguments, str):
        try:
            arguments = json.loads(raw_arguments) if raw_arguments.strip() else {}
        except json.JSONDecodeError as error:
            return NativeCall(call_id, name, {}, meta, f"Tool arguments are not valid JSON: {error.msg}.")
    if arguments is None:
        arguments = {}
    if not isinstance(arguments, dict):
        return NativeCall(call_id, name, {}, meta, "Tool 'arguments' must be a JSON object.")
    return NativeCall(call_id, name, arguments, meta)


def uses_text_protocol(ai_type: str, model: str) -> bool:
    """
    Whether a model refused tool definitions before (its calls go through the text protocol)

    Args:
        ai_type (str): provider value
        model (str): model
    Returns:
        bool: True when native tools must not be sent
    """
    return (ai_type, model) in _TEXT_PROTOCOL_MODELS


def remember_text_protocol(ai_type: str, model: str) -> None:
    """
    Remember that a model refuses tool definitions

    Args:
        ai_type (str): provider value
        model (str): model
    Returns:
        None
    """
    _TEXT_PROTOCOL_MODELS.add((ai_type, model))


def refuses_tools(status: int, body: str) -> bool:
    """
    Whether an error answer is a refusal of the tool definitions

    Args:
        status (int): HTTP status
        body (str): error body
    Returns:
        bool: True for a client error mentioning tools or functions
    """
    lowered = body.lower()
    return status in TOOL_REFUSAL_STATUSES and any(word in lowered for word in TOOL_REFUSAL_WORDS)


@contextmanager
def open_stream(
    request: TurnRequest, label: str, url: str, payload: JsonDict, headers: Optional[JsonDict] = None
) -> Iterator[Iterator[str]]:
    """
    POST a streamed request and yield its decoded, non-empty lines

    Args:
        request (TurnRequest): request
        label (str): provider name for errors
        url (str): endpoint
        payload (JsonDict): JSON body
        headers (Optional[JsonDict]): HTTP headers
    Returns:
        Iterator[Iterator[str]]: lines, stopping when cancelled
    Raises:
        ToolsUnsupportedError: when tools were sent and the provider refused them
    """
    with ai.requests.post(url, headers=headers, json=payload, stream=True, timeout=request.timeout) as response:
        if response.status_code != 200:
            if request.effort_sent and refuses_effort(response.status_code, response.text):
                raise EffortUnsupportedError(response.text)
            if request.tools and refuses_tools(response.status_code, response.text):
                raise ToolsUnsupportedError(response.text)
            raise provider_error(label, response.status_code, response.text)

        def lines() -> Iterator[str]:
            for raw in response.iter_lines():
                if request.cancelled():
                    return
                if raw:
                    yield raw.decode("utf-8") if isinstance(raw, bytes) else str(raw)

        yield lines()


def sse_payloads(lines: Iterator[str]) -> Iterator[JsonDict]:
    """
    Decode server-sent event lines into JSON objects (malformed ones are logged and skipped)

    Args:
        lines (Iterator[str]): stream lines
    Returns:
        Iterator[JsonDict]: decoded events, ending at [DONE]
    """
    for line in lines:
        data = line[len(SSE_PREFIX) :] if line.startswith(SSE_PREFIX) else line
        if data == SSE_DONE:
            return
        try:
            decoded = json.loads(data)
        except json.JSONDecodeError:
            logger.warning("AI >> Malformed stream line skipped: %r", line)
            continue
        if isinstance(decoded, dict):
            yield decoded


def parameters_schema(spec: ToolSpec) -> Optional[JsonDict]:
    """
    Argument schema of a tool, None when it takes no argument (Gemini refuses empty objects)

    Args:
        spec (ToolSpec): tool
    Returns:
        Optional[JsonDict]: schema
    """
    return spec.parameters if spec.parameters.get("properties") else None


def text_of(parts: Sequence[JsonDict]) -> str:
    """
    Join the text parts of a message

    Args:
        parts (Sequence[JsonDict]): message parts
    Returns:
        str: text
    """
    return "\n".join(part["text"] for part in parts if part.get("type") == "text" and part.get("text"))


def parts_of(message: Message, kind: str) -> list[JsonDict]:
    """
    Parts of one type in a message

    Args:
        message (Message): message
        kind (str): part type
    Returns:
        list[JsonDict]: parts
    """
    return [part for part in message.get("content", []) if part.get("type") == kind]


# MARK: OpenAI-compatible and Mistral


def openai_content(parts: Sequence[JsonDict], ai_type: str, text_only: bool) -> object:
    """
    Content of an OpenAI-compatible message: text and images

    Args:
        parts (Sequence[JsonDict]): message parts
        ai_type (str): provider value (Mistral takes image URLs as plain strings)
        text_only (bool): the provider only takes plain text
    Returns:
        object: text, or a list of content parts
    """
    if text_only:
        return text_of(parts)
    content: list[JsonDict] = []
    for part in parts:
        if part.get("type") == "text":
            content.append({"type": "text", "text": part["text"]})
        elif part.get("type") == "image":
            mime_type, data = ai.encode_image_b64(part["path"])
            url = f"data:{mime_type};base64,{data}"
            content.append({"type": "image_url", "image_url": url if ai_type == "Mistral" else {"url": url}})
    return content


def openai_messages(messages: Sequence[Message], ai_type: str, text_only: bool) -> list[JsonDict]:
    """
    Convert messages to the OpenAI chat completions format

    Args:
        messages (Sequence[Message]): neutral messages
        ai_type (str): provider value
        text_only (bool): the provider only takes plain text
    Returns:
        list[JsonDict]: API messages
    """
    converted: list[JsonDict] = []
    for message in messages:
        if message["role"] == "tool":
            converted += [
                {"role": "tool", "tool_call_id": part["id"], "name": part["name"], "content": part["text"]}
                for part in parts_of(message, "tool_result")
            ]
            continue
        calls = parts_of(message, "tool_call")
        if not calls:
            converted.append(
                {"role": message["role"], "content": openai_content(message["content"], ai_type, text_only)}
            )
            continue
        converted.append(
            {
                "role": "assistant",
                "content": text_of(message["content"]),
                "tool_calls": [
                    {
                        "id": call["id"],
                        "type": "function",
                        "function": {"name": call["name"], "arguments": json.dumps(call["arguments"])},
                    }
                    for call in calls
                ],
            }
        )
    return converted


def openai_tools(tools: Sequence[ToolSpec]) -> list[JsonDict]:
    """
    Declare tools in the OpenAI format

    Args:
        tools (Sequence[ToolSpec]): tools
    Returns:
        list[JsonDict]: function declarations
    """
    return [
        {
            "type": "function",
            "function": {"name": spec.name, "description": spec.description, "parameters": spec.parameters},
        }
        for spec in tools
    ]


def delta_reasoning(data: JsonDict) -> str:
    """
    Reasoning text of an OpenAI-compatible stream chunk (DeepSeek, vLLM, OpenRouter, Groq)

    Args:
        data (JsonDict): stream chunk
    Returns:
        str: reasoning text, empty when none
    """
    choices = data.get("choices") or []
    delta = (choices[0].get("delta") or {}) if choices else {}
    return str(delta.get("reasoning_content") or delta.get("reasoning") or "")


def read_openai_call_deltas(pending: dict[int, JsonDict], data: JsonDict) -> None:
    """
    Accumulate streamed tool call fragments by index

    Args:
        pending (dict[int, JsonDict]): calls being assembled (changed in place)
        data (JsonDict): stream chunk
    Returns:
        None
    """
    for choice in data.get("choices") or []:
        for delta in (choice.get("delta") or {}).get("tool_calls") or []:
            slot = pending.setdefault(int(delta.get("index", len(pending))), {"id": "", "name": "", "arguments": ""})
            function = delta.get("function") or {}
            slot["id"] = delta.get("id") or slot["id"]
            slot["name"] = function.get("name") or slot["name"]
            slot["arguments"] += function.get("arguments") or ""


def openai_turn(request: TurnRequest, collector: Collector) -> None:
    """
    Ask an OpenAI-compatible provider (OpenAI, DeepSeek, Groq, Mistral, custom) and stream its answer

    Args:
        request (TurnRequest): request
        collector (Collector): receives text and calls
    Returns:
        None
    """
    ai_type = request.ai_type
    endpoint = (
        ai.Endpoint("Mistral", MISTRAL_URL, ai.get_setting("mistral_api_key"))
        if ai_type == "Mistral"
        else ai.openai_endpoint(ai_type)
    )
    text_only = ai_type in ai.TEXT_ONLY_PROVIDERS or is_custom_provider(ai_type)
    payload: JsonDict = {
        "model": request.model,
        "messages": openai_messages(request.messages, ai_type, text_only),
        "stream": True,
        **ai.stream_usage_options(ai_type),
        **request.with_effort(openai_fields(ai_type, request.effort)),
    }
    if request.tools:
        payload["tools"] = openai_tools(request.tools)
    headers = {"Authorization": f"Bearer {endpoint.api_key}", "Content-Type": "application/json"}
    pending: dict[int, JsonDict] = {}
    with open_stream(request, endpoint.label, endpoint.url, payload, headers) as lines:
        for data in sse_payloads(lines):
            read_openai_usage(request.meter, data)
            collector.add_thinking(delta_reasoning(data))
            collector.add_text(ai.delta_text(data))
            read_openai_call_deltas(pending, data)
    collector.calls = [
        decoded_call(slot["id"] or new_call_id(), slot["name"], slot["arguments"])
        for _index, slot in sorted(pending.items())
    ]


# MARK: Claude


def claude_content(message: Message) -> list[JsonDict]:
    """
    Content blocks of a Claude message: text, images and tool uses

    Args:
        message (Message): neutral message (not system, not tool)
    Returns:
        list[JsonDict]: content blocks
    """
    replayed = [part for part in message["content"] if part.get("type") == "provider_content"]
    if replayed:
        # Blocks as Claude returned them, thinking signatures included: sent back unchanged.
        return list(replayed[0]["blocks"])
    blocks: list[JsonDict] = []
    for part in message["content"]:
        kind = part.get("type")
        if kind == "text" and part.get("text"):
            blocks.append({"type": "text", "text": part["text"]})
        elif kind == "image":
            mime_type, data = ai.encode_image_b64(part["path"])
            blocks.append({"type": "image", "source": {"type": "base64", "media_type": mime_type, "data": data}})
        elif kind == "tool_call":
            blocks.append({"type": "tool_use", "id": part["id"], "name": part["name"], "input": part["arguments"]})
    return blocks


def claude_messages(messages: Sequence[Message]) -> tuple[str, list[JsonDict]]:
    """
    Convert messages to the Anthropic format: system text apart, tool results as user blocks

    Args:
        messages (Sequence[Message]): neutral messages
    Returns:
        tuple[str, list[JsonDict]]: system text and API messages
    """
    system: list[str] = []
    converted: list[JsonDict] = []
    for message in messages:
        if message["role"] == "system":
            system.append(text_of(message["content"]))
        elif message["role"] == "tool":
            converted.append(
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "tool_result",
                            "tool_use_id": part["id"],
                            "content": part["text"],
                            "is_error": not part["ok"],
                        }
                        for part in parts_of(message, "tool_result")
                    ],
                }
            )
        else:
            converted.append({"role": message["role"], "content": claude_content(message)})
    return "\n".join(system), converted


def start_claude_block(block: JsonDict) -> JsonDict:
    """
    Empty record of a content block Claude starts streaming

    Args:
        block (JsonDict): content_block of a content_block_start event
    Returns:
        JsonDict: record filled by the following deltas
    """
    kind = block.get("type")
    if kind == "tool_use":
        return {"type": "tool_use", "id": block.get("id", ""), "name": block.get("name", ""), "json": ""}
    if kind == "thinking":
        return {"type": "thinking", "thinking": "", "signature": ""}
    if kind == "redacted_thinking":
        return {"type": "redacted_thinking", "data": block.get("data", "")}
    return {"type": "text", "text": ""}


def read_claude_event(data: JsonDict, blocks: dict[int, JsonDict], collector: Collector) -> None:
    """
    Apply one Claude stream event: block starts, text and thinking deltas, signatures, argument fragments

    Args:
        data (JsonDict): stream event
        blocks (dict[int, JsonDict]): content blocks being assembled, by block index (changed in place)
        collector (Collector): receives text and thinking
    Returns:
        None
    """
    kind = data.get("type")
    index = int(data.get("index", 0))
    if kind == "content_block_start":
        blocks[index] = start_claude_block(data.get("content_block") or {})
        return
    if kind != "content_block_delta":
        return
    delta = data.get("delta") or {}
    block = blocks.setdefault(index, {"type": "text", "text": ""})
    delta_kind = delta.get("type")
    if delta_kind == "text_delta":
        collector.add_text(delta.get("text", ""))
        block["text"] = block.get("text", "") + delta.get("text", "")
    elif delta_kind == "thinking_delta":
        collector.add_thinking(delta.get("thinking", ""))
        block["thinking"] = block.get("thinking", "") + delta.get("thinking", "")
    elif delta_kind == "signature_delta":
        block["signature"] = block.get("signature", "") + delta.get("signature", "")
    elif delta_kind == "input_json_delta":
        block["json"] = block.get("json", "") + delta.get("partial_json", "")


def claude_block(record: JsonDict, call: Optional[NativeCall]) -> Optional[JsonDict]:
    """
    Content block to replay from a streamed record

    Args:
        record (JsonDict): assembled block
        call (Optional[NativeCall]): decoded call of a tool_use block
    Returns:
        Optional[JsonDict]: block as the API expects it back, None for empty text
    """
    kind = record["type"]
    if kind == "tool_use" and call is not None:
        return {"type": "tool_use", "id": call.id, "name": call.name, "input": call.arguments}
    if kind == "thinking":
        return {"type": "thinking", "thinking": record["thinking"], "signature": record["signature"]}
    if kind == "redacted_thinking":
        return {"type": "redacted_thinking", "data": record["data"]}
    return {"type": "text", "text": record["text"]} if record.get("text") else None


def claude_turn(request: TurnRequest, collector: Collector) -> None:
    """
    Ask Claude and stream its answer (thinking blocks kept for the next round)

    Args:
        request (TurnRequest): request
        collector (Collector): receives text, thinking and calls
    Returns:
        None
    """
    system, messages = claude_messages(request.messages)
    payload: JsonDict = {"model": request.model, "max_tokens": CLAUDE_MAX_TOKENS, "messages": messages, "stream": True}
    payload.update(request.with_effort(claude_fields(request.effort)))
    if system:
        payload["system"] = system
    if request.tools:
        payload["tools"] = [
            {"name": spec.name, "description": spec.description, "input_schema": spec.parameters}
            for spec in request.tools
        ]
    headers = {
        "x-api-key": ai.get_setting("anthropic_api_key"),
        "anthropic-version": CLAUDE_VERSION,
        "Content-Type": "application/json",
    }
    blocks: dict[int, JsonDict] = {}
    with open_stream(request, "Claude", CLAUDE_URL, payload, headers) as lines:
        for data in sse_payloads(line for line in lines if line.startswith(SSE_PREFIX)):
            read_claude_usage(request.meter, data)
            read_claude_event(data, blocks, collector)
    content: list[JsonDict] = []
    for _index, record in sorted(blocks.items()):
        call = None
        if record["type"] == "tool_use":
            call = decoded_call(record["id"] or new_call_id(), record["name"], record["json"])
            collector.calls.append(call)
        block = claude_block(record, call)
        if block is not None:
            content.append(block)
    request.provider_content = content


# MARK: Gemini


def gemini_parts(message: Message) -> list[JsonDict]:
    """
    Parts of a Gemini message: text, images and function calls (with their thought signature)

    Args:
        message (Message): neutral message (not system, not tool)
    Returns:
        list[JsonDict]: parts
    """
    parts: list[JsonDict] = []
    for part in message["content"]:
        kind = part.get("type")
        if kind == "text" and part.get("text"):
            parts.append({"text": part["text"]})
        elif kind == "image":
            mime_type, data = ai.encode_image_b64(part["path"])
            parts.append({"inlineData": {"mimeType": mime_type, "data": data}})
        elif kind == "tool_call":
            parts.append(
                {"functionCall": {"name": part["name"], "args": part["arguments"]}, **(part.get("meta") or {})}
            )
    return parts


def gemini_contents(messages: Sequence[Message]) -> tuple[str, list[JsonDict]]:
    """
    Convert messages to the Gemini format: system text apart, tool results as function responses

    Args:
        messages (Sequence[Message]): neutral messages
    Returns:
        tuple[str, list[JsonDict]]: system text and contents
    """
    system: list[str] = []
    contents: list[JsonDict] = []
    for message in messages:
        if message["role"] == "system":
            system.append(text_of(message["content"]))
        elif message["role"] == "tool":
            contents.append(
                {
                    "role": "user",
                    "parts": [
                        {"functionResponse": {"name": part["name"], "response": {"result": part["text"]}}}
                        for part in parts_of(message, "tool_result")
                    ],
                }
            )
        else:
            contents.append(
                {"role": "model" if message["role"] == "assistant" else "user", "parts": gemini_parts(message)}
            )
    return "\n".join(system), contents


def read_gemini_parts(data: JsonDict, collector: Collector) -> None:
    """
    Apply one Gemini stream chunk: text (thoughts skipped) and function calls

    Args:
        data (JsonDict): stream chunk
        collector (Collector): receives text and calls
    Returns:
        None
    """
    for candidate in data.get("candidates") or []:
        for part in (candidate.get("content") or {}).get("parts") or []:
            if "functionCall" in part:
                call = part["functionCall"]
                meta = {"thoughtSignature": part["thoughtSignature"]} if "thoughtSignature" in part else None
                collector.calls.append(decoded_call(new_call_id(), call.get("name", ""), call.get("args"), meta))
            elif part.get("thought"):
                collector.add_thinking(str(part.get("text") or ""))
            elif part.get("text"):
                collector.add_text(part["text"])


def gemini_turn(request: TurnRequest, collector: Collector) -> None:
    """
    Ask Gemini and stream its answer

    Args:
        request (TurnRequest): request
        collector (Collector): receives text and calls
    Returns:
        None
    """
    system, contents = gemini_contents(request.messages)
    payload: JsonDict = {"contents": contents, **request.with_effort(gemini_fields(request.effort))}
    if system:
        payload["systemInstruction"] = {"parts": [{"text": system}]}
    if request.tools:
        declarations = []
        for spec in request.tools:
            declaration: JsonDict = {"name": spec.name, "description": spec.description}
            schema = parameters_schema(spec)
            if schema is not None:
                declaration["parameters"] = schema
            declarations.append(declaration)
        payload["tools"] = [{"functionDeclarations": declarations}]
    url = GEMINI_URL.format(model=request.model, key=ai.get_setting("gemini_api_key"))
    with open_stream(request, "Gemini", url, payload) as lines:
        for data in sse_payloads(lines):
            read_gemini_usage(request.meter, data)
            read_gemini_parts(data, collector)


# MARK: Ollama


def ollama_messages(messages: Sequence[Message]) -> list[JsonDict]:
    """
    Convert messages to the Ollama /api/chat format

    Args:
        messages (Sequence[Message]): neutral messages
    Returns:
        list[JsonDict]: API messages
    """
    converted: list[JsonDict] = []
    for message in messages:
        if message["role"] == "tool":
            converted += [
                {"role": "tool", "content": part["text"], "tool_name": part["name"]}
                for part in parts_of(message, "tool_result")
            ]
            continue
        entry: JsonDict = {"role": message["role"], "content": text_of(message["content"])}
        images = [ai.encode_image_b64(part["path"])[1] for part in parts_of(message, "image")]
        if images:
            entry["images"] = images
        calls = parts_of(message, "tool_call")
        if calls:
            entry["tool_calls"] = [
                {"function": {"name": call["name"], "arguments": call["arguments"]}} for call in calls
            ]
        converted.append(entry)
    return converted


def ollama_turn(request: TurnRequest, collector: Collector) -> None:
    """
    Ask a local Ollama model and stream its answer

    Args:
        request (TurnRequest): request
        collector (Collector): receives text and calls
    Returns:
        None
    """
    server = ai.get_setting("ollama_server", DEFAULT_OLLAMA_SERVER)
    payload: JsonDict = {
        "model": request.model,
        "messages": ollama_messages(request.messages),
        "stream": True,
        "options": {
            "num_ctx": ai.parse_token_count(str(ai.get_context_size(request.model))),
            "num_keep": OLLAMA_KEEP_TOKENS,
        },
        **request.with_effort(ollama_fields(request.model, request.effort)),
    }
    if request.tools:
        payload["tools"] = openai_tools(request.tools)
    with open_stream(request, "Ollama", f"{server}/api/chat", payload) as lines:
        for data in sse_payloads(lines):
            read_ollama_usage(request.meter, data)
            message = data.get("message") or {}
            collector.add_thinking(message.get("thinking") or "")
            collector.add_text(message.get("content") or "")
            for call in message.get("tool_calls") or []:
                function = call.get("function") or {}
                collector.calls.append(decoded_call(new_call_id(), function.get("name", ""), function.get("arguments")))
            if data.get("done"):
                break


# MARK: Entry point


def provider_turn(ai_type: str) -> Callable[[TurnRequest, Collector], None]:
    """
    Pick the request function of a provider

    Args:
        ai_type (str): provider value
    Returns:
        Callable[[TurnRequest, Collector], None]: request function
    Raises:
        ValueError: when the provider is unknown
    """
    if ai_type == "llama":
        return ollama_turn
    if ai_type == "Mistral" or ai.is_openai_compatible(ai_type):
        return openai_turn
    if ai_type == "Gemini":
        return gemini_turn
    if ai_type == "Claude":
        return claude_turn
    raise ValueError(f"Unsupported AI type: {ai_type}")


def request_chat_turn(
    setting_prefix: str,
    messages: list[Message],
    tools: Optional[Sequence[ToolSpec]] = None,
    stream_callback: StreamCallback = None,
    cancel_event: Optional[Event] = None,
    routing: Optional[tuple[str, str]] = None,
    thinking_callback: StreamCallback = None,
    effort: ThinkingEffort = DEFAULT_EFFORT,
) -> ChatTurn:
    """
    Ask a chat model, declaring tools natively when given

    Args:
        setting_prefix (str): task prefix of the routing settings
        messages (list[Message]): neutral messages, system first
        tools (Optional[Sequence[ToolSpec]]): tools to declare (None or empty: plain chat)
        stream_callback (StreamCallback): receives each text chunk
        cancel_event (Optional[Event]): stops reading the stream when set
        routing (Optional[tuple[str, str]]): provider and model instead of the task's routing
        thinking_callback (StreamCallback): receives each reasoning chunk (kept out of the answer)
        effort (ThinkingEffort): thinking effort (retried with the provider default when the model refuses it)
    Returns:
        ChatTurn: provider, model, text and calls (calls None when no tools were declared)
    Raises:
        ToolsUnsupportedError: when tools were declared and the model refused them
    """
    ai_type, model = routing or ai.read_routing(setting_prefix)
    messages = ai.apply_to_messages(ai.task_instruction(setting_prefix), messages)
    input_estimate = ai.messages_tokens(messages)
    ai.check_request_size(setting_prefix, input_estimate)
    request = TurnRequest(
        setting_prefix,
        ai_type,
        model,
        messages,
        tools or (),
        ai.get_setting("chat_llm_timeout_seconds", DEFAULT_TIMEOUT_SECONDS),
        cancel_event,
        effort=DEFAULT_EFFORT if (ai_type, model) in _NO_EFFORT_MODELS else effort,
    )
    collector = Collector(stream_callback, thinking_callback)
    try:
        provider_turn(ai_type)(request, collector)
    except EffortUnsupportedError:
        logger.info("AI >> %s %s refuses thinking effort fields: using the provider default", ai_type, model)
        _NO_EFFORT_MODELS.add((ai_type, model))
        request.effort, request.effort_sent = DEFAULT_EFFORT, False
        provider_turn(ai_type)(request, collector)
    collector.close()
    ai.finish_call(setting_prefix, ai_type, model, request.meter, input_estimate, collector.text)
    return ChatTurn(
        ai_type,
        model,
        collector.text,
        collector.calls if tools else None,
        request.provider_content,
        thinking=collector.thinking,
        input_tokens=input_estimate if request.meter.input_tokens is None else request.meter.input_tokens,
        output_tokens=request.meter.output_tokens,
    )
