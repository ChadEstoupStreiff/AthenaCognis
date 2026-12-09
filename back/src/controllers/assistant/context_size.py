"""How full the model's context is before the next message: conversation, summary and tools."""

import json
from dataclasses import asdict
from datetime import date
from typing import Optional

from controllers.assistant.catalog import available_tools, select_tools, tools_prompt
from controllers.assistant.chat_context import ChatContext
from controllers.assistant.config import load_config
from controllers.assistant.item_tools import READ_TOOL_NAME
from controllers.assistant.model_call import tool_specs
from controllers.ChatManager import ChatManager
from tools.token_count import count_tokens

JsonDict = dict[str, object]


def tools_tokens(session_id: str, tool_names: Optional[list[str]]) -> tuple[int, bool]:
    """
    Tokens the picked tools add (prompt rules and declarations) and whether attachments go by reference

    Args:
        session_id (str): conversation id, empty for a new one
        tool_names (Optional[list[str]]): tools picked in the composer, None for all allowed
    Returns:
        tuple[int, bool]: tokens, and whether read_item is available
    """
    history = ChatManager.get_chat_messages(session_id) if session_id else []
    tools = select_tools(available_tools(load_config(), ChatContext(session_id, history)), tool_names)
    if not tools:
        return 0, False
    declarations = json.dumps([asdict(spec) for spec in tool_specs(tools)])
    return count_tokens(tools_prompt(tools, date.today(), (), True)) + count_tokens(
        declarations
    ), READ_TOOL_NAME in tools


def context_size(session_id: Optional[str], tool_names: Optional[list[str]]) -> JsonDict:
    """
    Context usage of the next answer, without summarizing anything

    Args:
        session_id (Optional[str]): conversation id, None for a new conversation
        tool_names (Optional[list[str]]): tools picked in the composer, None for all allowed
    Returns:
        JsonDict: used, budget and window tokens, message counts, tools tokens
    """
    extra, references = tools_tokens(session_id or "", tool_names)
    usage = ChatManager.prompt_window(session_id or "", references).usage
    return {**asdict(usage), "used_tokens": usage.used_tokens + extra, "tools_tokens": extra}
