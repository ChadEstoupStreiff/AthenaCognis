"""Answer language of each AI task (Settings → AI routing → Language)."""

import re

SETTING_SUFFIX = "_language"
ADAPT_PROMPT_KEY = "language.adapt"
FIXED_PROMPT_KEY = "language.fixed"
LANGUAGE_PLACEHOLDER = "{language}"
MAX_LANGUAGE_LENGTH = 40
WHITESPACE = re.compile(r"\s+")


def clean_language(stored: object) -> str:
    """
    Normalize a stored language name (single line, bounded length)

    Args:
        stored (object): setting value, empty or not a string = adapt to content
    Returns:
        str: language name, empty to adapt to the content
    """
    if not isinstance(stored, str):
        return ""
    return WHITESPACE.sub(" ", stored).strip()[:MAX_LANGUAGE_LENGTH].strip()


def language_instruction(language: str, adapt_rule: str, fixed_rule: str) -> str:
    """
    Build the language instruction of a task

    Args:
        language (str): cleaned language name, empty to adapt to the content
        adapt_rule (str): rule used when no language is chosen
        fixed_rule (str): rule with a `{language}` placeholder
    Returns:
        str: instruction
    """
    if not language:
        return adapt_rule.strip()
    return fixed_rule.replace(LANGUAGE_PLACEHOLDER, language).strip()


def combine_instructions(*instructions: str) -> str:
    """
    Join instructions with blank lines, empty ones left out

    Args:
        *instructions (str): instructions
    Returns:
        str: combined instruction, empty when all are empty
    """
    return "\n\n".join(part.strip() for part in instructions if part.strip())
