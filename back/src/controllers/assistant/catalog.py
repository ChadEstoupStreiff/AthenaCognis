"""Tools offered to a conversation and the system prompt that teaches them."""

from collections.abc import Collection, Sequence
from datetime import date

from controllers.assistant.chat_context import ChatContext
from controllers.assistant.config import AssistantConfig
from controllers.assistant.read_tools import READ_TOOLS
from controllers.assistant.registry import Tool, describe
from controllers.assistant.write_tools import WRITE_TOOLS
from tools.prompts import get_prompt, render

TOOLS_PROMPT_KEY = "chat.tools"
ASK_FIRST_PROMPT_KEY = "chat.tools_ask"
CONTEXT_PROMPT_KEY = "chat.tools_context"
CONTEXT_EDIT_TOOL = "edit_chat_context"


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
    tools = list(READ_TOOLS) + (list(WRITE_TOOLS) if config.tools_allow_write else [])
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
        list[dict[str, object]]: name, description, writes, group and whether the settings enable it
    """
    sample = ChatContext("", [])
    every_tool = list(READ_TOOLS) + list(sample.tools()) + list(WRITE_TOOLS)
    enabled = available_tools(config, sample)
    return [
        {
            "name": tool.name,
            "description": tool.description,
            "writes": tool.writes,
            "group": tool.group,
            "enabled": tool.name in enabled,
        }
        for tool in every_tool
    ]


def tools_prompt(tools: dict[str, Tool], today: date, ask: Collection[str] = ()) -> str:
    """
    Write the system prompt part that lists the tools, the call format and the approval rule

    Args:
        tools (dict[str, Tool]): available tools
        today (date): current day, so relative dates can be resolved
        ask (Collection[str]): tools whose calls wait for the user's approval
    Returns:
        str: prompt text
    """
    parts = [
        render(
            TOOLS_PROMPT_KEY,
            tools="\n".join(describe(tool) for tool in tools.values()),
            today=today.isoformat(),
        )
    ]
    asked = [name for name in tools if name in ask]
    if asked:
        parts.append(render(ASK_FIRST_PROMPT_KEY, tools=", ".join(asked)))
    if CONTEXT_EDIT_TOOL in tools:
        parts.append(get_prompt(CONTEXT_PROMPT_KEY))
    return "\n\n".join(parts)
