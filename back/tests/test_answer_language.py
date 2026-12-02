import pytest

from tools import ai
from tools.answer_language import (
    clean_language,
    combine_instructions,
    language_instruction,
)

ADAPT = "Use the content's language."
FIXED = "Write in {language}."


def test_clean_language_normalizes_input() -> None:
    """
    Collapse whitespace, bound the length and drop non-strings

    Returns:
        None
    """
    assert clean_language("  Brazilian\n Portuguese ") == "Brazilian Portuguese"
    assert clean_language("x" * 100) == "x" * 40
    assert clean_language(None) == ""
    assert clean_language(3) == ""


def test_language_instruction_adapts_or_fixes() -> None:
    """
    Use the adapt rule without language, the filled fixed rule otherwise

    Returns:
        None
    """
    assert language_instruction("", ADAPT, FIXED) == ADAPT
    assert language_instruction("French", ADAPT, FIXED) == "Write in French."


def test_combine_instructions_skips_empty_parts() -> None:
    """
    Join non-empty instructions with a blank line

    Returns:
        None
    """
    assert combine_instructions("Be brief.", " ", "Write in French.") == (
        "Be brief.\n\nWrite in French."
    )
    assert combine_instructions("", "") == ""


@pytest.mark.parametrize(
    ("language", "expected"),
    [("", "language of the content"), ("Japanese", "Write your answer in Japanese")],
)
def test_task_instruction_reads_the_task_language(
    monkeypatch: pytest.MonkeyPatch, language: str, expected: str
) -> None:
    """
    Add the language rule of the task's own setting, even with no style rule

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
        language (str): stored language of the task
        expected (str): text the instruction must contain
    Returns:
        None
    """
    settings = {"ai_style_instruction": "", "mail_language": language, "chat_language": "German"}
    monkeypatch.setattr(ai, "get_setting", lambda key, default=None: settings.get(key, default))
    instruction = ai.task_instruction("mail")
    assert expected in instruction
    assert "German" not in instruction
