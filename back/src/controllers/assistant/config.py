"""Assistant settings: retrieval (RAG) and tools, read once per generation."""

from dataclasses import dataclass

from views.settings import get_setting

RAG_ENABLED_KEY = "chat_rag_enabled"
RAG_AUTO_INDEX_KEY = "chat_rag_auto_index"
TOOLS_ENABLED_KEY = "chat_tools_enabled"
TOOLS_ALLOW_WRITE_KEY = "chat_tools_allow_write"
TOOLS_MAX_ROUNDS_KEY = "chat_tools_max_rounds"

DEFAULT_MAX_ROUNDS = 5
MIN_ROUNDS = 1
MAX_ROUNDS = 20


@dataclass(frozen=True)
class AssistantConfig:
    """Assistant switches and limits."""

    rag_enabled: bool
    tools_enabled: bool
    tools_allow_write: bool
    tools_max_rounds: int


def setting_flag(key: str, default: bool) -> bool:
    """
    Read a boolean setting, falling back when unset or not a boolean

    Args:
        key (str): setting key
        default (bool): value when unset
    Returns:
        bool: setting value
    """
    value = get_setting(key, default)
    return value if isinstance(value, bool) else default


def setting_number(key: str, default: float) -> float:
    """
    Read a numeric setting, falling back when unset or not a number

    Args:
        key (str): setting key
        default (float): value when unset
    Returns:
        float: setting value
    """
    value = get_setting(key, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    return float(value)


def load_config() -> AssistantConfig:
    """
    Read the assistant settings

    Returns:
        AssistantConfig: current settings
    """
    rounds = int(setting_number(TOOLS_MAX_ROUNDS_KEY, DEFAULT_MAX_ROUNDS))
    return AssistantConfig(
        rag_enabled=setting_flag(RAG_ENABLED_KEY, True),
        tools_enabled=setting_flag(TOOLS_ENABLED_KEY, True),
        tools_allow_write=setting_flag(TOOLS_ALLOW_WRITE_KEY, True),
        tools_max_rounds=min(MAX_ROUNDS, max(MIN_ROUNDS, rounds)),
    )
