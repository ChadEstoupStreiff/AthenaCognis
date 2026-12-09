"""
Thinking effort of a chat request, translated for each provider.

Levels: "default" (send nothing, the provider decides), "off", "low", "medium", "high", "max".
Providers or models that refuse these fields are retried without them (see chat_turn).
"""

from typing import Any, Literal

ThinkingEffort = Literal["default", "off", "low", "medium", "high", "max"]
EFFORT_LEVELS: tuple[ThinkingEffort, ...] = ("default", "off", "low", "medium", "high", "max")
DEFAULT_EFFORT: ThinkingEffort = "default"
# Claude: adaptive thinking, depth set by effort; "off" asks for the least thinking the model allows.
CLAUDE_EFFORT = {"off": "low", "low": "low", "medium": "medium", "high": "high", "max": "max"}
# Room for thinking on top of the answer when Claude thinks on purpose.
CLAUDE_THINKING_MAX_TOKENS = 32000
# OpenAI-style reasoning_effort (OpenAI, Groq, DeepSeek, custom providers): no "max" level.
OPENAI_EFFORT = {"low": "low", "medium": "medium", "high": "high", "max": "high"}
OPENAI_MINIMAL = "minimal"
# Gemini thinking budget in tokens per level (0 turns thinking off on models that allow it).
GEMINI_BUDGET = {"off": 0, "low": 1024, "medium": 8192, "high": 16384, "max": 24576}
# Ollama gpt-oss takes levels; other thinking models take a flag.
OLLAMA_LEVEL_MODELS = ("gpt-oss",)
OLLAMA_LEVEL = {"low": "low", "medium": "medium", "high": "high", "max": "high"}
# Statuses and words of a refusal of these fields (model without thinking or effort control).
EFFORT_REFUSAL_STATUSES = (400, 422)
EFFORT_REFUSAL_WORDS = ("thinking", "reasoning", "effort", "output_config", "think")

JsonDict = dict[str, Any]


def clean_effort(value: object) -> ThinkingEffort:
    """
    Read an effort level, falling back to the provider default

    Args:
        value (object): stored or requested level
    Returns:
        ThinkingEffort: valid level
    """
    return value if isinstance(value, str) and value in EFFORT_LEVELS else DEFAULT_EFFORT  # type: ignore[return-value]


def claude_fields(effort: ThinkingEffort) -> JsonDict:
    """
    Claude request fields for an effort level

    Args:
        effort (ThinkingEffort): level
    Returns:
        JsonDict: thinking and output_config fields (empty for the default)
    """
    if effort == DEFAULT_EFFORT:
        return {}
    if effort == "off":
        return {"output_config": {"effort": CLAUDE_EFFORT[effort]}}
    return {
        "thinking": {"type": "adaptive", "display": "summarized"},
        "output_config": {"effort": CLAUDE_EFFORT[effort]},
        "max_tokens": CLAUDE_THINKING_MAX_TOKENS,
    }


def openai_fields(ai_type: str, effort: ThinkingEffort) -> JsonDict:
    """
    OpenAI-compatible request fields for an effort level (Mistral takes none)

    Args:
        ai_type (str): provider value
        effort (ThinkingEffort): level
    Returns:
        JsonDict: reasoning_effort field, or empty
    """
    if effort == DEFAULT_EFFORT or ai_type == "Mistral":
        return {}
    if effort == "off":
        return {"reasoning_effort": OPENAI_MINIMAL} if ai_type == "ChatGPT" else {}
    return {"reasoning_effort": OPENAI_EFFORT[effort]}


def gemini_fields(effort: ThinkingEffort) -> JsonDict:
    """
    Gemini request fields for an effort level (thoughts returned so they reach the Thinking box)

    Args:
        effort (ThinkingEffort): level
    Returns:
        JsonDict: generationConfig field, or empty
    """
    if effort == DEFAULT_EFFORT:
        return {}
    config = {"thinkingBudget": GEMINI_BUDGET[effort], "includeThoughts": effort != "off"}
    return {"generationConfig": {"thinkingConfig": config}}


def ollama_fields(model: str, effort: ThinkingEffort) -> JsonDict:
    """
    Ollama request fields for an effort level

    Args:
        model (str): model name
        effort (ThinkingEffort): level
    Returns:
        JsonDict: think field, or empty
    """
    if effort == DEFAULT_EFFORT:
        return {}
    if effort == "off":
        return {"think": False}
    if any(family in model for family in OLLAMA_LEVEL_MODELS):
        return {"think": OLLAMA_LEVEL[effort]}
    return {"think": True}


def refuses_effort(status: int, body: str) -> bool:
    """
    Whether an error answer is a refusal of the thinking or effort fields

    Args:
        status (int): HTTP status
        body (str): error body
    Returns:
        bool: True for a client error mentioning thinking, reasoning or effort
    """
    lowered = body.lower()
    return status in EFFORT_REFUSAL_STATUSES and any(word in lowered for word in EFFORT_REFUSAL_WORDS)
