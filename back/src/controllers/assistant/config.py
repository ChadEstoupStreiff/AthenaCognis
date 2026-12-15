"""Assistant settings: retrieval (RAG) and tools, read once per generation."""

from dataclasses import dataclass

from views.settings import get_setting

RAG_ENABLED_KEY = "chat_rag_enabled"
RAG_AUTO_INDEX_KEY = "chat_rag_auto_index"
TOOLS_ENABLED_KEY = "chat_tools_enabled"
TOOLS_ALLOW_WRITE_KEY = "chat_tools_allow_write"
TOKEN_BUDGET_KEY = "chat_answer_token_budget"
MINUTES_BUDGET_KEY = "chat_answer_minutes"
SELF_CHECK_KEY = "chat_self_check"


@dataclass(frozen=True)
class AssistantConfig:
    """Assistant switches and limits."""

    rag_enabled: bool
    tools_enabled: bool
    tools_allow_write: bool
    # Tokens the model may write in one answer, 0 for no limit.
    answer_token_budget: int
    # Minutes one answer may take, 0 for no limit.
    answer_minutes: float
    # Review an answer that used tools before giving it.
    self_check: bool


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
    return AssistantConfig(
        rag_enabled=setting_flag(RAG_ENABLED_KEY, True),
        tools_enabled=setting_flag(TOOLS_ENABLED_KEY, True),
        tools_allow_write=setting_flag(TOOLS_ALLOW_WRITE_KEY, True),
        answer_token_budget=max(0, int(setting_number(TOKEN_BUDGET_KEY, 0))),
        answer_minutes=max(0.0, setting_number(MINUTES_BUDGET_KEY, 0)),
        self_check=setting_flag(SELF_CHECK_KEY, False),
    )
