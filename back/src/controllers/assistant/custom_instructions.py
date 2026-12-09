"""User's custom instructions for the assistant, added to the chat system prompt (Settings → Assistant)."""

from views.settings import get_setting

CUSTOM_INSTRUCTIONS_SETTING = "chat_custom_instructions"
CUSTOM_INSTRUCTIONS_HEADER = "User's instructions for your behavior (follow them unless they conflict with your tool or safety rules):"


def custom_instructions() -> str:
    """
    Read the user's custom chat instructions (empty = none)

    Returns:
        str: trimmed instructions
    """
    value = get_setting(CUSTOM_INSTRUCTIONS_SETTING, "")
    return value.strip() if isinstance(value, str) else ""


def with_custom_instructions(system_text: str, instructions: str) -> str:
    """
    Append the user's custom instructions to the system prompt

    Args:
        system_text (str): base system prompt
        instructions (str): user's instructions, empty to leave the prompt as is
    Returns:
        str: system prompt with the instructions
    """
    cleaned = instructions.strip()
    if not cleaned:
        return system_text
    return f"{system_text}\n\n{CUSTOM_INSTRUCTIONS_HEADER}\n{cleaned}"
