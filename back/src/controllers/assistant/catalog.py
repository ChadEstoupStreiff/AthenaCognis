"""Tools offered to a conversation and the system prompt that teaches them."""

from collections.abc import Collection, Sequence
from dataclasses import asdict
from datetime import date

from controllers.assistant.activity_tools import ACTIVITY_TOOLS
from controllers.assistant.calendar_tools import CALENDAR_TOOLS
from controllers.assistant.chat_context import ChatContext
from controllers.assistant.code_tools import CODE_TOOLS
from controllers.assistant.item_tools import ITEM_TOOLS
from controllers.assistant.config import AssistantConfig
from controllers.assistant.library_tools import LIBRARY_TOOLS
from controllers.assistant.mail_tools import MAIL_TOOLS
from controllers.assistant.meeting_tools import MEETING_TOOLS
from controllers.assistant.memory_tools import MEMORY_TOOLS
from controllers.assistant.note_tools import NOTE_TOOLS
from controllers.assistant.people_tools import PEOPLE_TOOLS
from controllers.assistant.project_tools import PROJECT_TOOLS
from controllers.assistant.read_tools import READ_TOOLS
from controllers.assistant.registry import Tool, describe
from controllers.assistant.scratch_tools import SCRATCH_TOOLS
from controllers.assistant.web_tools import WEB_TOOLS
from controllers.assistant.write_tools import WRITE_TOOLS
from tools.prompts import get_prompt, render

TOOLS_PROMPT_KEY = "chat.tools"
TEXT_PROTOCOL_PROMPT_KEY = "chat.tools_text"
ASK_FIRST_PROMPT_KEY = "chat.tools_ask"
CONTEXT_PROMPT_KEY = "chat.tools_context"
CONTEXT_EDIT_TOOL = "edit_chat_context"
# Every app-wide tool; those with writes=True are offered only when "Allow changes" is on.
ALL_TOOLS: tuple[Tool, ...] = (
    *READ_TOOLS,
    *ITEM_TOOLS,
    *WRITE_TOOLS,
    *LIBRARY_TOOLS,
    *SCRATCH_TOOLS,
    *PROJECT_TOOLS,
    *CALENDAR_TOOLS,
    *PEOPLE_TOOLS,
    *MAIL_TOOLS,
    *NOTE_TOOLS,
    *MEETING_TOOLS,
    *ACTIVITY_TOOLS,
    *WEB_TOOLS,
    *CODE_TOOLS,
    *MEMORY_TOOLS,
)


def available_tools(config: AssistantConfig, context: ChatContext | None = None) -> dict[str, Tool]:
    """
    Tools allowed by the settings, by name

    Args:
        config (AssistantConfig): assistant settings
        context (ChatContext | None): conversation whose context tools are offered
    Returns:
        dict[str, Tool]: tools (empty when tools are off)
    """
    if not config.tools_enabled:
        return {}
    tools = [tool for tool in ALL_TOOLS if config.tools_allow_write or not tool.writes]
    tools += list(context.tools()) if context is not None else []
    return {tool.name: tool for tool in tools}


def select_tools(tools: dict[str, Tool], names: Sequence[str] | None) -> dict[str, Tool]:
    """
    Keep the tools picked for a message

    Args:
        tools (dict[str, Tool]): tools allowed by the settings
        names (Sequence[str] | None): picked tool names, None for all
    Returns:
        dict[str, Tool]: picked tools that are allowed
    """
    if names is None:
        return tools
    picked = set(names)
    return {name: tool for name, tool in tools.items() if name in picked}


def tool_summaries(config: AssistantConfig) -> list[dict[str, object]]:
    """
    Describe every tool for the Tools popup and the settings page

    Args:
        config (AssistantConfig): assistant settings
    Returns:
        list[dict[str, object]]: name, description, writes, group, arguments and whether the settings enable it
    """
    sample = ChatContext("", [])
    every_tool = list(ALL_TOOLS) + list(sample.tools())
    enabled = available_tools(config, sample)
    return [
        {
            "name": tool.name,
            "description": tool.description,
            "writes": tool.writes,
            "group": tool.group,
            "enabled": tool.name in enabled,
            "params": [asdict(param) for param in tool.params],
        }
        for tool in every_tool
    ]


def tools_prompt(tools: dict[str, Tool], today: date, ask: Collection[str] = (), native: bool = False) -> str:
    """
    Write the system prompt part with the tool rules, the approval rule and (text protocol) the tools and call format

    Args:
        tools (dict[str, Tool]): available tools
        today (date): current day, so relative dates can be resolved
        ask (Collection[str]): tools whose calls wait for the user's approval
        native (bool): tools are declared through the provider's API (no list or call format in the prompt)
    Returns:
        str: prompt text
    """
    parts = [render(TOOLS_PROMPT_KEY, today=today.isoformat())]
    if not native:
        parts.append(render(TEXT_PROTOCOL_PROMPT_KEY, tools="\n".join(describe(tool) for tool in tools.values())))
    asked = [name for name in tools if name in ask]
    if asked:
        parts.append(render(ASK_FIRST_PROMPT_KEY, tools=", ".join(asked)))
    if CONTEXT_EDIT_TOOL in tools:
        parts.append(get_prompt(CONTEXT_PROMPT_KEY))
    return "\n\n".join(parts)
