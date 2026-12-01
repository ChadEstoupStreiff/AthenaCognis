"""Tool loop: generate, run the calls the model wrote, feed results back, until a final answer."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from controllers.assistant.approval import DECLINED_RESULT
from controllers.assistant.protocol import (
    ToolCall,
    format_results,
    parse_tool_calls,
    strip_tool_blocks,
)
from controllers.assistant.registry import Tool, ToolOutcome, execute

Message = dict[str, object]
ROUNDS_EXHAUSTED_NOTE = "_Stopped: the tool call limit was reached before a final answer._"


@dataclass
class LoopHooks:
    """Callbacks of the loop: generation, progress and cancellation."""

    generate: Callable[[list[Message]], str]
    on_round: Callable[[], None] = lambda: None
    on_outcome: Callable[[ToolOutcome], None] = lambda outcome: None
    cancelled: Callable[[], bool] = lambda: False
    approve: Callable[[list[ToolCall]], list[bool]] = lambda calls: [True] * len(calls)
    asks: Callable[[str], bool] = lambda name: False


@dataclass
class LoopResult:
    """Final answer and every tool outcome, in order."""

    answer: str
    outcomes: list[ToolOutcome] = field(default_factory=list)


def text_message(role: str, text: str) -> Message:
    """
    Build a text-only chat message

    Args:
        role (str): "user" or "assistant"
        text (str): content
    Returns:
        Message: message
    """
    return {"role": role, "content": [{"type": "text", "text": text}]}


def run_call(tools: Mapping[str, Tool], call: ToolCall) -> ToolOutcome:
    """
    Run one decoded call (invalid blocks become error outcomes)

    Args:
        tools (Mapping[str, Tool]): available tools
        call (ToolCall): call
    Returns:
        ToolOutcome: outcome
    """
    if call.error is not None:
        return ToolOutcome(call.name, call.arguments, False, call.error)
    return execute(tools, call.name, call.arguments)


def run_round(tools: Mapping[str, Tool], calls: list[ToolCall], hooks: LoopHooks) -> list[ToolOutcome]:
    """
    Ask approval for the runnable calls of a round, then run the approved ones (others report their error)

    Args:
        tools (Mapping[str, Tool]): available tools
        calls (list[ToolCall]): calls written by the model
        hooks (LoopHooks): approval callback
    Returns:
        list[ToolOutcome]: one outcome per call, declined calls included
    """
    askable = [call for call in calls if call.error is None and call.name in tools and hooks.asks(call.name)]
    decisions = iter(hooks.approve(askable) if askable else [])
    outcomes = []
    for call in calls:
        if call in askable and not next(decisions, False):
            outcomes.append(ToolOutcome(call.name, call.arguments, False, DECLINED_RESULT))
        else:
            outcomes.append(run_call(tools, call))
    return outcomes


def final_answer(raw: str, exhausted: bool) -> str:
    """
    Clean the last answer of the loop

    Args:
        raw (str): last model answer
        exhausted (bool): whether it still asked for tools
    Returns:
        str: answer shown to the user
    """
    answer = strip_tool_blocks(raw)
    if not exhausted:
        return answer
    return f"{answer}\n\n{ROUNDS_EXHAUSTED_NOTE}".strip()


def run_tool_loop(
    messages: list[Message],
    tools: Mapping[str, Tool],
    max_rounds: int,
    hooks: LoopHooks,
) -> LoopResult:
    """
    Answer a conversation, letting the model call tools up to max_rounds times

    Args:
        messages (list[Message]): conversation, system prompt first
        tools (Mapping[str, Tool]): tools the model may call
        max_rounds (int): tool rounds allowed before the answer is taken as is
        hooks (LoopHooks): generation and progress callbacks
    Returns:
        LoopResult: final answer and tool outcomes
    """
    conversation = list(messages)
    outcomes: list[ToolOutcome] = []
    for round_index in range(max_rounds + 1):
        hooks.on_round()
        raw = hooks.generate(conversation)
        calls = parse_tool_calls(raw)
        if not calls or hooks.cancelled():
            return LoopResult(final_answer(raw, False), outcomes)
        if round_index == max_rounds:
            return LoopResult(final_answer(raw, True), outcomes)
        round_outcomes = run_round(tools, calls, hooks)
        if hooks.cancelled():
            return LoopResult(final_answer(raw, False), outcomes)
        for outcome in round_outcomes:
            hooks.on_outcome(outcome)
        outcomes.extend(round_outcomes)
        conversation += [text_message("assistant", raw), text_message("user", format_results(round_outcomes))]
    return LoopResult("", outcomes)
