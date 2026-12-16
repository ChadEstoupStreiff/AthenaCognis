import pytest

from tools.model_pricing import (
    GRID_CO2_GRAMS_PER_WH,
    LARGE,
    MEDIUM,
    SMALL,
    ModelPrice,
    price_of,
    request_cost,
    request_energy_wh,
    size_class,
)


def test_price_uses_longest_prefix() -> None:
    """
    Pick the most specific price prefix of a model

    Returns:
        None
    """
    assert price_of("Claude", "claude-opus-5-5") == ModelPrice(4.0, 20.0)
    assert price_of("Claude", "claude-opus-5") == ModelPrice(5.0, 25.0)
    assert price_of("ChatGPT", "gpt-5-mini-2025") == ModelPrice(0.25, 2.0)


def test_local_is_free_and_unknown_unpriced() -> None:
    """
    Give local providers a zero price and unknown models none

    Returns:
        None
    """
    assert price_of("llama", "qwen3:8b") == ModelPrice(0.0, 0.0)
    assert price_of("Claude", "unknown") is None
    assert price_of("My vLLM", "x") is None


def test_request_cost() -> None:
    """
    Price tokens per million

    Returns:
        None
    """
    assert request_cost(ModelPrice(4.0, 20.0), 1_000_000, 500_000) == pytest.approx(14.0)


def test_size_class_and_energy() -> None:
    """
    Guess size from the name and weigh input tokens lightly

    Returns:
        None
    """
    assert size_class("claude-haiku-5-5") is SMALL
    assert size_class("claude-opus-5-5") is LARGE
    assert size_class("mystery") is MEDIUM
    energy = request_energy_wh("mystery", 10_000, 1_000)
    assert energy == pytest.approx(2_000 * MEDIUM.output_wh_per_thousand / 1_000)
    assert energy * GRID_CO2_GRAMS_PER_WH > 0
