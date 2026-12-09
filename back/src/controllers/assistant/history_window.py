"""
Conversation window: which messages fit the model's context, and a running summary of the older ones.

When the conversation outgrows the budget, the oldest messages leave the prompt; a summary of them
(stored on the conversation, extended as more messages leave) takes their place. A few extra messages
are summarized each time, so the summary is not rewritten at every answer.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Optional

from controllers.assistant.protocol import strip_tool_blocks
from tools.prompts import render
from tools.token_count import count_tokens

SUMMARY_PROMPT_KEY = "chat.history_summary"
# Tokens kept free for the summary when older messages leave the window.
SUMMARY_RESERVE_TOKENS = 800
# Extra messages summarized beyond those that no longer fit (fewer summary rewrites).
SUMMARY_HEADROOM_MESSAGES = 4
# Characters of each message given to the summarizer.
SUMMARY_INPUT_CHARS = 1500
SUMMARY_HEADER = "--- Summary of the earlier conversation ({count} older messages not shown) ---"
NO_SUMMARY = "(none yet)"

logger = logging.getLogger(__name__)

Turn = dict[str, object]


@dataclass(frozen=True)
class ContextUsage:
    """How full the model's context is for the next answer."""

    # Tokens of the prompt: system text, kept messages, summary (tools and the draft are added by callers).
    used_tokens: int
    # Tokens the conversation may use (70% of the model window, or the token limit set in AI routing).
    budget_tokens: int
    # Context window of the model.
    window_tokens: int
    total_messages: int
    # Older messages replaced by the summary.
    summarized_messages: int
    # Older messages out of the window that the summary does not cover yet (summarized at the next answer).
    pending_messages: int


@dataclass(frozen=True)
class StoredSummary:
    """Summary stored on a conversation and how many of its first messages it covers."""

    text: str
    covered: int


def first_kept(turn_tokens: Sequence[int], remaining: int) -> int:
    """
    Index of the oldest message that fits, filling the budget from the newest (the latest always stays)

    Args:
        turn_tokens (Sequence[int]): tokens per message, oldest first
        remaining (int): tokens available for messages
    Returns:
        int: index of the first kept message (0 when everything fits)
    """
    start = len(turn_tokens)
    for index in range(len(turn_tokens) - 1, -1, -1):
        cost = turn_tokens[index]
        if index != len(turn_tokens) - 1 and cost > remaining:
            break
        remaining -= cost
        start = index
    return start


def summary_cutoff(dropped: int, total: int) -> int:
    """
    How many first messages a new summary covers: the dropped ones plus some headroom, never the latest

    Args:
        dropped (int): messages that no longer fit
        total (int): messages in the conversation
    Returns:
        int: messages to summarize
    """
    return min(total - 1, dropped + SUMMARY_HEADROOM_MESSAGES)


def transcript(history: Sequence[dict[str, object]]) -> str:
    """
    Plain text of messages for the summarizer (tool blocks removed, long messages cut)

    Args:
        history (Sequence[dict[str, object]]): stored messages, oldest first
    Returns:
        str: "User: ..." / "Assistant: ..." lines
    """
    lines = []
    for message in history:
        speaker = "User" if message.get("user") == "user" else "Assistant"
        text = strip_tool_blocks(str(message.get("content") or ""))
        lines.append(f"{speaker}: {text[:SUMMARY_INPUT_CHARS]}")
    return "\n\n".join(lines)


def summary_part(summary: StoredSummary) -> Turn:
    """
    System message part carrying the summary

    Args:
        summary (StoredSummary): summary and the messages it covers
    Returns:
        Turn: text part
    """
    return {"type": "text", "text": f"{SUMMARY_HEADER.format(count=summary.covered)}\n{summary.text}"}


def summary_prompt(previous: Optional[StoredSummary], history: Sequence[dict[str, object]]) -> str:
    """
    Prompt extending a summary with the messages it does not cover yet

    Args:
        previous (Optional[StoredSummary]): current summary, None when there is none
        history (Sequence[dict[str, object]]): messages to add (those after the covered ones)
    Returns:
        str: prompt
    """
    return render(
        SUMMARY_PROMPT_KEY,
        summary=previous.text if previous is not None else NO_SUMMARY,
        conversation=transcript(history),
    )


def summary_tokens(summary: Optional[StoredSummary]) -> int:
    """
    Tokens of the summary part

    Args:
        summary (Optional[StoredSummary]): summary
    Returns:
        int: tokens, 0 when there is none
    """
    return count_tokens(str(summary_part(summary)["text"])) if summary is not None else 0
