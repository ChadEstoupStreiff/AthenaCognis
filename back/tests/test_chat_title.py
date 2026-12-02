"""AI-chosen conversation titles: when they run and how answers are read."""

from controllers.assistant.chat_title import (
    DESCRIPTION_MAX_LENGTH,
    TITLE_MAX_LENGTH,
    TitleUpdate,
    conversation_excerpt,
    due_for_title,
    parse_title_answer,
    propose_title,
)

CURRENT = TitleUpdate("Old", "Old topic.")


def messages(*senders: str) -> list[dict[str, object]]:
    """
    Stored messages with the given senders

    Args:
        senders (str): "user", a model label or "system-error"
    Returns:
        list[dict[str, object]]: messages, numbered contents
    """
    return [{"user": sender, "content": f"m{index}"} for index, sender in enumerate(senders)]


def test_title_is_due_after_first_answer_then_every_third_question() -> None:
    """
    Check the title on the first exchange, then every 3 user messages
    """
    due = [due_for_title(messages(*["user", "ai"] * count)) for count in range(1, 8)]
    assert due == [True, False, True, False, False, True, False]


def test_answer_parsing_tolerates_fences_and_detects_no_change() -> None:
    """
    Read fenced JSON, clamp lengths, return None when unchanged or unreadable
    """
    long_title = "x" * (TITLE_MAX_LENGTH + 10)
    raw = f'```json\n{{"title": "{long_title}", "description": "{"y" * 400}"}}\n```'
    update = parse_title_answer(raw, CURRENT)
    assert update is not None
    assert len(update.title) == TITLE_MAX_LENGTH and len(update.description) == DESCRIPTION_MAX_LENGTH
    assert parse_title_answer('{"title": "Old", "description": "Old topic."}', CURRENT) is None
    assert parse_title_answer("Sure! Here is a title.", CURRENT) is None
    assert parse_title_answer('{"title": ""}', CURRENT) is None
    assert parse_title_answer('{"title": "New"}', CURRENT) == TitleUpdate("New", "Old topic.")


def test_excerpt_keeps_first_and_recent_messages_without_errors_or_tool_tokens() -> None:
    """
    Show the first question and the latest turns, skip system messages, hide tool syntax
    """
    history = messages("user", "ai", "system-error", "user", "ai", "user", "ai")
    history[-1]["content"] = 'Done.<|channel|>commentary to=functions.x{"a": 1}<|call|>'
    text = conversation_excerpt(history)
    assert text.startswith("User: m0")
    assert "m1" not in text and "system" not in text and "<|" not in text
    assert text.endswith("Assistant: Done.")


def test_propose_fills_the_prompt() -> None:
    """
    Send the current title and the excerpt to the model
    """
    prompts: list[str] = []

    def generate(prompt: str) -> str:
        prompts.append(prompt)
        return '{"title": "New", "description": "New topic."}'

    assert propose_title(CURRENT, messages("user", "ai"), generate) == TitleUpdate("New", "New topic.")
    assert "Old" in prompts[0] and "User: m0" in prompts[0] and "{conversation}" not in prompts[0]
    assert propose_title(CURRENT, [], generate) is None
