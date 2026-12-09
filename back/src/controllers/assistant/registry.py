"""Tool declarations, typed argument access and execution."""

import json
import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

ParamType = Literal["string", "integer", "number", "boolean", "string[]"]
# Context a tool works on: the section of the Tools picker.
ToolGroup = Literal[
    "files", "projects", "time", "people", "notes", "activity", "conversation", "internet", "code", "profile"
]
MAX_RESULT_CHARS = 8000
TRUNCATION_MARK = "\n…[truncated]"

logger = logging.getLogger(__name__)


class ToolError(Exception):
    """Raised by a tool for a problem the model can fix (bad argument, unknown item)."""


@dataclass(frozen=True)
class ToolParam:
    """One argument of a tool."""

    name: str
    type: ParamType
    description: str
    required: bool = False


class ToolArgs:
    """Typed, validated access to the arguments of one call."""

    def __init__(self, values: Mapping[str, object]) -> None:
        """
        Wrap raw arguments

        Args:
            values (Mapping[str, object]): arguments decoded from the model call
        Returns:
            None
        """
        self._values = dict(values)

    def has(self, name: str) -> bool:
        """
        Tell whether an argument was given (not absent, null or empty)

        Args:
            name (str): argument name
        Returns:
            bool: True when given
        """
        return self._values.get(name) not in (None, "", [])

    def text(self, name: str, default: str | None = None) -> str | None:
        """
        Read a text argument

        Args:
            name (str): argument name
            default (Optional[str]): value when absent or empty
        Returns:
            Optional[str]: stripped text, or default
        Raises:
            ToolError: when the value is not text
        """
        value = self._values.get(name)
        if value is None:
            return default
        if not isinstance(value, (str, int, float)) or isinstance(value, bool):
            raise ToolError(f"Argument '{name}' must be text.")
        stripped = str(value).strip()
        return stripped or default

    def required_text(self, name: str) -> str:
        """
        Read a mandatory text argument

        Args:
            name (str): argument name
        Returns:
            str: stripped text
        Raises:
            ToolError: when missing or empty
        """
        value = self.text(name)
        if value is None:
            raise ToolError(f"Argument '{name}' is required.")
        return value

    def number(self, name: str, default: float | None = None) -> float | None:
        """
        Read a numeric argument (numbers written as text are accepted)

        Args:
            name (str): argument name
            default (Optional[float]): value when absent
        Returns:
            Optional[float]: number, or default
        Raises:
            ToolError: when the value is not a number
        """
        value = self._values.get(name)
        if value is None or value == "":
            return default
        if isinstance(value, bool):
            raise ToolError(f"Argument '{name}' must be a number.")
        try:
            return float(value)  # type: ignore[arg-type]
        except (TypeError, ValueError) as error:
            raise ToolError(f"Argument '{name}' must be a number.") from error

    def integer(self, name: str, default: int) -> int:
        """
        Read an integer argument

        Args:
            name (str): argument name
            default (int): value when absent
        Returns:
            int: integer
        Raises:
            ToolError: when the value is not a number
        """
        value = self.number(name)
        return default if value is None else int(value)

    def flag(self, name: str, default: bool = False) -> bool:
        """
        Read a boolean argument ("true"/"false" text accepted)

        Args:
            name (str): argument name
            default (bool): value when absent
        Returns:
            bool: value
        """
        value = self._values.get(name)
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            return value.strip().lower() in ("true", "yes", "1")
        return default

    def strings(self, name: str) -> list[str]:
        """
        Read a list of texts (a single text becomes a one-item list)

        Args:
            name (str): argument name
        Returns:
            list[str]: non-empty stripped texts
        Raises:
            ToolError: when the value is neither text nor a list of texts
        """
        value = self._values.get(name)
        if value is None:
            return []
        items: Sequence[object] = [value] if isinstance(value, str) else value  # type: ignore[assignment]
        if not isinstance(items, (list, tuple)):
            raise ToolError(f"Argument '{name}' must be a list of texts.")
        return [str(item).strip() for item in items if str(item).strip()]


ToolHandler = Callable[[ToolArgs], object]


@dataclass(frozen=True)
class Tool:
    """A function the assistant can call."""

    name: str
    description: str
    handler: ToolHandler
    params: Sequence[ToolParam] = field(default_factory=tuple)
    # Changes the user's data (gated by "Allow changes"); edit_chat_context only edits the conversation.
    writes: bool = False
    # Section of the Tools picker (by context: files, projects, mail and people...).
    group: ToolGroup = "files"


@dataclass(frozen=True)
class ToolOutcome:
    """Result of one call, shown to the model and stored with the answer."""

    name: str
    arguments: dict[str, object]
    ok: bool
    result: str


def serialize(value: object) -> str:
    """
    Turn a tool result into compact text, truncated for the context window

    Args:
        value (object): result (text, or JSON-serializable data)
    Returns:
        str: text result
    """
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    if len(text) <= MAX_RESULT_CHARS:
        return text
    return text[:MAX_RESULT_CHARS] + TRUNCATION_MARK


def missing_params(tool: Tool, arguments: Mapping[str, object]) -> list[str]:
    """
    List required arguments absent from a call

    Args:
        tool (Tool): tool
        arguments (Mapping[str, object]): call arguments
    Returns:
        list[str]: missing argument names
    """
    return [
        param.name
        for param in tool.params
        if param.required and arguments.get(param.name) in (None, "", [])
    ]


def execute(tools: Mapping[str, Tool], name: str, arguments: dict[str, object]) -> ToolOutcome:
    """
    Run one tool call, turning every expected failure into an error result

    Args:
        tools (Mapping[str, Tool]): tools available to this conversation
        name (str): called tool
        arguments (dict[str, object]): call arguments
    Returns:
        ToolOutcome: outcome
    """
    tool = tools.get(name)
    if tool is None:
        return ToolOutcome(name, arguments, False, f"Unknown tool '{name}'. Available: {', '.join(tools)}.")
    missing = missing_params(tool, arguments)
    if missing:
        return ToolOutcome(name, arguments, False, f"Missing required argument(s): {', '.join(missing)}.")
    try:
        return ToolOutcome(name, arguments, True, serialize(tool.handler(ToolArgs(arguments))))
    except ToolError as error:
        return ToolOutcome(name, arguments, False, str(error))
    except (OSError, ValueError, LookupError, RuntimeError) as error:
        logger.exception("Tool %s failed", name)
        return ToolOutcome(name, arguments, False, f"Tool failed: {error}")


def describe(tool: Tool) -> str:
    """
    Describe a tool for the system prompt

    Args:
        tool (Tool): tool
    Returns:
        str: one block: name, description and arguments
    """
    lines = [f"- {tool.name}: {tool.description}"]
    for param in tool.params:
        marker = "required" if param.required else "optional"
        lines.append(f"    - {param.name} ({param.type}, {marker}): {param.description}")
    return "\n".join(lines)
