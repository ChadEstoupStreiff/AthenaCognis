"""Estimated cost and environmental impact of AI requests, from public list prices and energy figures."""

from dataclasses import dataclass

# Tokens a list price is given for
TOKENS_PER_PRICE_UNIT = 1_000_000
TOKENS_PER_ENERGY_UNIT = 1_000
# Providers running on the user's own hardware: no per-token bill
LOCAL_PROVIDERS = frozenset({"llama"})
# World average grid carbon intensity (g CO2e per Wh, IEA ~480 g/kWh)
GRID_CO2_GRAMS_PER_WH = 0.48
# Data-center water use (on-site cooling + power generation), mL per Wh
WATER_ML_PER_WH = 1.8
# Reading a prompt token costs a fraction of generating one
INPUT_ENERGY_RATIO = 0.1


@dataclass(frozen=True)
class ModelPrice:
    """List price of a model, USD per million tokens."""

    input_per_million: float
    output_per_million: float


@dataclass(frozen=True)
class SizeClass:
    """Energy of a model size class, Wh per thousand output tokens."""

    name: str
    output_wh_per_thousand: float


SMALL = SizeClass("small", 0.05)
MEDIUM = SizeClass("medium", 0.3)
LARGE = SizeClass("large", 1.2)

# Model name fragments of each size class, checked small first
SMALL_MARKERS = ("nano", "mini", "haiku", "flash-lite", "lite", "small", "tiny", "1b", "3b", "7b", "8b", "9b")
LARGE_MARKERS = ("opus", "fable", "mythos", "large", "pro", "70b", "72b", "405b", "reasoner", "gpt-5")

# Public list prices, per provider: model id prefix → price (longest prefix wins)
PRICES: dict[str, dict[str, ModelPrice]] = {
    "Claude": {
        "claude-fable-5-2": ModelPrice(8.0, 40.0),
        "claude-fable-5-1": ModelPrice(10.0, 50.0),
        "claude-fable-5": ModelPrice(10.0, 50.0),
        "claude-opus-5-5": ModelPrice(4.0, 20.0),
        "claude-opus-5": ModelPrice(5.0, 25.0),
        "claude-opus-4": ModelPrice(5.0, 25.0),
        "claude-sonnet-5": ModelPrice(2.0, 10.0),
        "claude-sonnet-4": ModelPrice(3.0, 15.0),
        "claude-haiku-5-5": ModelPrice(0.1, 0.5),
        "claude-haiku-4": ModelPrice(1.0, 5.0),
    },
    "ChatGPT": {
        "gpt-5-nano": ModelPrice(0.05, 0.4),
        "gpt-5-mini": ModelPrice(0.25, 2.0),
        "gpt-5": ModelPrice(1.25, 10.0),
        "gpt-4.1-nano": ModelPrice(0.1, 0.4),
        "gpt-4.1-mini": ModelPrice(0.4, 1.6),
        "gpt-4.1": ModelPrice(2.0, 8.0),
        "gpt-4o-mini": ModelPrice(0.15, 0.6),
        "gpt-4o": ModelPrice(2.5, 10.0),
        "o4-mini": ModelPrice(1.1, 4.4),
        "o3": ModelPrice(2.0, 8.0),
    },
    "Gemini": {
        "gemini-2.5-flash-lite": ModelPrice(0.1, 0.4),
        "gemini-2.5-flash": ModelPrice(0.3, 2.5),
        "gemini-2.5-pro": ModelPrice(1.25, 10.0),
        "gemini-2.0-flash": ModelPrice(0.1, 0.4),
    },
    "Mistral": {
        "mistral-large": ModelPrice(2.0, 6.0),
        "mistral-medium": ModelPrice(0.4, 2.0),
        "mistral-small": ModelPrice(0.1, 0.3),
        "ministral-8b": ModelPrice(0.1, 0.1),
        "ministral-3b": ModelPrice(0.04, 0.04),
        "codestral": ModelPrice(0.3, 0.9),
        "pixtral-large": ModelPrice(2.0, 6.0),
    },
    "DeepSeek": {
        "deepseek-chat": ModelPrice(0.27, 1.1),
        "deepseek-reasoner": ModelPrice(0.55, 2.19),
    },
    "Groq": {
        "llama-3.1-8b": ModelPrice(0.05, 0.08),
        "llama-3.3-70b": ModelPrice(0.59, 0.79),
        "openai/gpt-oss-120b": ModelPrice(0.15, 0.75),
        "openai/gpt-oss-20b": ModelPrice(0.1, 0.5),
    },
}


def price_of(provider: str, model: str) -> ModelPrice | None:
    """
    Find the list price of a provider model

    Args:
        provider (str): stored provider value
        model (str): model id
    Returns:
        ModelPrice | None: price (zero for local providers), None when unknown
    """
    if provider in LOCAL_PROVIDERS:
        return ModelPrice(0.0, 0.0)
    table = PRICES.get(provider, {})
    name = model.lower()
    matches = [prefix for prefix in table if name.startswith(prefix)]
    if not matches:
        return None
    return table[max(matches, key=len)]


def request_cost(price: ModelPrice, input_tokens: int, output_tokens: int) -> float:
    """
    Compute the cost of some tokens at a list price

    Args:
        price (ModelPrice): price
        input_tokens (int): input tokens
        output_tokens (int): output tokens
    Returns:
        float: cost in USD
    """
    billed = input_tokens * price.input_per_million + output_tokens * price.output_per_million
    return billed / TOKENS_PER_PRICE_UNIT


def size_class(model: str) -> SizeClass:
    """
    Guess the size class of a model from its name

    Args:
        model (str): model id
    Returns:
        SizeClass: size class (medium when the name gives no hint)
    """
    name = model.lower()
    if any(marker in name for marker in SMALL_MARKERS):
        return SMALL
    if any(marker in name for marker in LARGE_MARKERS):
        return LARGE
    return MEDIUM


def request_energy_wh(model: str, input_tokens: int, output_tokens: int) -> float:
    """
    Estimate the energy some tokens took

    Args:
        model (str): model id
        input_tokens (int): input tokens
        output_tokens (int): output tokens
    Returns:
        float: energy in Wh
    """
    weighted = output_tokens + input_tokens * INPUT_ENERGY_RATIO
    return weighted * size_class(model).output_wh_per_thousand / TOKENS_PER_ENERGY_UNIT
