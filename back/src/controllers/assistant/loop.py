"""
Tool loop: generate, run the calls the model made, feed results back, until a final answer.

Calls come natively (the provider's tool API) or as ```tool blocks in the text; results go back in the
matching form. Once a call brought outside content into the answer (web page, mail, file), every call
to a tool that changes data waits for the user's approval until the answer ends.

There is no round limit: an answer stops when the model gives a final answer, when the user stops it,
when its budget (tokens or time) is spent, or when the model repeats the same calls. An answer that
used tools is reviewed once by the model before it is given.
"""

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace

from controllers.assistant.approval import APPROVED, DECLINED, DECLINED_RESULT, ArgumentValue, Decision
from controllers.assistant.protocol import (
    ModelReply,
    ToolCall,
    format_results,
    parse_tool_calls,
    strip_tool_blocks,
)
from controllers.assistant.registry import Tool, ToolOutcome, execute

Message = dict[str, object]
ROUNDS_EXHAUSTED_NOTE = "_Stopped: the tool call limit was reached before a final answer._"
REPEAT_NOTE = "_Stopped: the assistant kept repeating the same tool calls._"
# Identical consecutive rounds after which the answer stops.
MAX_REPEATED_ROUNDS = 3
# Reply of a self-check that finds nothing to change.
REVIEW_OK = "OK"
EDITED_NOTE = "(The user edited the arguments before approving; the call ran with the arguments above.)"
TAINT_ARGUMENT_CHARS = 80


@dataclass
class LoopHooks:
    """Callbacks of the loop: generation, progress and cancellation."""

    # Text (the model writes ```tool blocks) or a reply with native calls.
    generate: Callable[[list[Message]], str | ModelReply]
    on_round: Callable[[], None] = lambda: None
    # Round about to run (1-based) and the most rounds allowed.
    on_round_number: Callable[[int, int], None] = lambda number, limit: None
    on_outcome: Callable[[ToolOutcome], None] = lambda outcome: None
    cancelled: Callable[[], bool] = lambda: False
    approve: Callable[[list[ToolCall]], list[Decision]] = lambda calls: [APPROVED] * len(calls)
    asks: Callable[[str], bool] = lambda name: False
    # Why the answer must stop now (budget spent), None to go on.
    stop_reason: Callable[[], str | None] = lambda: None
    # Message asking the model to review an answer that used tools; None skips the review.
    review_prompt: str | None = None
    on_review: Callable[[], None] = lambda: None


@dataclass
class LoopResult:
    """Final answer, every tool outcome in order, and whether the round limit cut the answer short."""

    answer: str
    outcomes: list[ToolOutcome] = field(default_factory=list)
    exhausted: bool = False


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


def as_reply(answer: str | ModelReply) -> ModelReply:
    """
    Read a generation: plain text carries its calls as ```tool blocks

    Args:
        answer (str | ModelReply): what the model answered
    Returns:
        ModelReply: reply (calls None for text)
    """
    return answer if isinstance(answer, ModelReply) else ModelReply(answer)


def reply_calls(reply: ModelReply) -> list[ToolCall]:
    """
    Calls of a reply: native ones, else the blocks written in its text

    Args:
        reply (ModelReply): model reply
    Returns:
        list[ToolCall]: calls in order
    """
    return reply.calls if reply.calls is not None else parse_tool_calls(reply.text)


def round_messages(reply: ModelReply, calls: list[ToolCall], outcomes: list[ToolOutcome]) -> list[Message]:
    """
    Messages recording one round: the model's turn, then the results in the form it understands

    Args:
        reply (ModelReply): model reply
        calls (list[ToolCall]): its calls
        outcomes (list[ToolOutcome]): one outcome per call
    Returns:
        list[Message]: assistant message, then a "tool" message (native) or a user message (text)
    """
    if reply.calls is None:
        return [text_message("assistant", reply.text), text_message("user", format_results(outcomes))]
    text = [{"type": "text", "text": reply.text}] if reply.text.strip() else []
    call_parts = [
        {"type": "tool_call", "id": call.id, "name": call.name, "arguments": call.arguments, "meta": call.meta}
        for call in calls
    ]
    results = [
        {"type": "tool_result", "id": call.id, "name": call.name, "text": outcome.result, "ok": outcome.ok}
        for call, outcome in zip(calls, outcomes, strict=True)
    ]
    replay = (
        [{"type": "provider_content", "blocks": reply.provider_content}] if reply.provider_content else []
    )
    return [{"role": "assistant", "content": replay + text + call_parts}, {"role": "tool", "content": results}]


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


def edited_call(tool: Tool, call: ToolCall, edits: Mapping[str, ArgumentValue]) -> ToolCall:
    """
    Apply the user's edits to a call: declared arguments only, empty values removed

    Args:
        tool (Tool): called tool
        call (ToolCall): call as the model wrote it
        edits (Mapping[str, ArgumentValue]): arguments as the user left them
    Returns:
        ToolCall: call to run
    """
    declared = {param.name for param in tool.params}
    arguments: dict[str, object] = {
        name: value for name, value in edits.items() if name in declared and value not in (None, "", [])
    }
    return ToolCall(call.name, arguments, id=call.id, meta=call.meta)


def run_approved(tools: Mapping[str, Tool], call: ToolCall, decision: Decision) -> ToolOutcome:
    """
    Run an asked call as the user decided: declined, as written, or with edited arguments

    Args:
        tools (Mapping[str, Tool]): available tools
        call (ToolCall): call written by the model
        decision (Decision): user's decision
    Returns:
        ToolOutcome: outcome
    """
    if not decision.approved:
        return ToolOutcome(call.name, call.arguments, False, DECLINED_RESULT)
    if decision.arguments is None:
        return run_call(tools, call)
    outcome = run_call(tools, edited_call(tools[call.name], call, decision.arguments))
    return ToolOutcome(outcome.name, outcome.arguments, outcome.ok, f"{EDITED_NOTE}\n{outcome.result}")


def forced_reason(tools: Mapping[str, Tool], call: ToolCall, taint: str | None) -> str | None:
    """
    Why a call must be approved whatever its mode: it changes data after outside content was read

    Args:
        tools (Mapping[str, Tool]): available tools
        call (ToolCall): call
        taint (str | None): outside content read earlier in this answer
    Returns:
        str | None: reason, None when the tool's own mode applies
    """
    tool = tools.get(call.name)
    if tool is not None and tool.approval_reason is not None:
        return tool.approval_reason
    if taint is None or tool is None or not tool.writes:
        return None
    return f"Asked because the assistant read outside content first: {taint}"


def run_round(
    tools: Mapping[str, Tool], calls: list[ToolCall], hooks: LoopHooks, taint: str | None = None
) -> list[ToolOutcome]:
    """
    Ask approval for the runnable calls of a round, then run the approved ones (others report their error)

    Args:
        tools (Mapping[str, Tool]): available tools
        calls (list[ToolCall]): calls written by the model
        hooks (LoopHooks): approval callback
        taint (str | None): outside content read earlier in this answer (writes then always ask)
    Returns:
        list[ToolOutcome]: one outcome per call, declined calls included
    """
    marked = [replace(call, reason=forced_reason(tools, call, taint)) for call in calls]
    askable = [
        call
        for call in marked
        if call.error is None and call.name in tools and (call.reason is not None or hooks.asks(call.name))
    ]
    decisions = iter(hooks.approve(askable) if askable else [])
    outcomes = []
    for call in marked:
        if call in askable:
            outcomes.append(run_approved(tools, call, next(decisions, DECLINED)))
        else:
            outcomes.append(run_call(tools, call))
    return outcomes


def taint_of(tools: Mapping[str, Tool], outcomes: list[ToolOutcome], current: str | None) -> str | None:
    """
    Outside content read so far: the first successful call to a tool that brings some in

    Args:
        tools (Mapping[str, Tool]): available tools
        outcomes (list[ToolOutcome]): outcomes of the round
        current (str | None): taint before the round
    Returns:
        str | None: "tool(arguments)" of the first such call, None when none happened
    """
    if current is not None:
        return current
    for outcome in outcomes:
        tool = tools.get(outcome.name)
        if outcome.ok and tool is not None and tool.taints(outcome.arguments):
            arguments = json.dumps(outcome.arguments, ensure_ascii=False, default=str)
            return f"{outcome.name}({arguments[:TAINT_ARGUMENT_CHARS]})"
    return None


def final_answer(raw: str, note: str | None = None) -> str:
    """
    Clean the last answer of the loop

    Args:
        raw (str): last model answer
        note (str | None): why the answer stopped early, None when it is complete
    Returns:
        str: answer shown to the user
    """
    answer = strip_tool_blocks(raw)
    return answer if note is None else f"{answer}\n\n{note}".strip()


def calls_signature(calls: list[ToolCall]) -> str:
    """
    Fingerprint of a round's calls, to notice a model repeating itself

    Args:
        calls (list[ToolCall]): calls of a round
    Returns:
        str: names and arguments as JSON
    """
    return json.dumps([[call.name, call.arguments] for call in calls], sort_keys=True, default=str)


@dataclass
class LoopState:
    """Progress of one answer."""

    conversation: list[Message]
    outcomes: list[ToolOutcome] = field(default_factory=list)
    taint: str | None = None
    rounds: int = 0
    last_signature: str = ""
    repeats: int = 0
    # Answer under review (the model may confirm it or write a corrected one).
    draft: str | None = None
    reviewed: bool = False


def early_stop(state: LoopState, calls: list[ToolCall], max_rounds: int | None, hooks: LoopHooks) -> str | None:
    """
    Why the answer stops before running these calls: round limit, budget spent or the same calls again

    Args:
        state (LoopState): answer progress (repeat count updated)
        calls (list[ToolCall]): calls of the round
        max_rounds (int | None): tool rounds allowed, None for no limit
        hooks (LoopHooks): budget check
    Returns:
        str | None: note added to the answer, None to run the calls
    """
    signature = calls_signature(calls)
    state.repeats = state.repeats + 1 if signature == state.last_signature else 1
    state.last_signature = signature
    if max_rounds is not None and state.rounds > max_rounds:
        return ROUNDS_EXHAUSTED_NOTE
    if state.repeats >= MAX_REPEATED_ROUNDS:
        return REPEAT_NOTE
    return hooks.stop_reason()


def finish(state: LoopState, reply: ModelReply, hooks: LoopHooks) -> LoopResult | None:
    """
    Handle a reply without calls: start the review of a tool-using answer, or give the final answer

    Args:
        state (LoopState): answer progress
        reply (ModelReply): reply without calls
        hooks (LoopHooks): review prompt and callback
    Returns:
        LoopResult | None: final result, None when the review was started (the loop goes on)
    """
    answer = final_answer(reply.text)
    if hooks.review_prompt is not None and state.outcomes and not state.reviewed:
        state.reviewed, state.draft = True, answer
        state.conversation += [text_message("assistant", reply.text), text_message("user", hooks.review_prompt)]
        hooks.on_review()
        return None
    if state.draft is not None and answer.strip().rstrip(".").upper() == REVIEW_OK:
        return LoopResult(state.draft, state.outcomes)
    return LoopResult(answer, state.outcomes)


def run_tool_loop(
    messages: list[Message],
    tools: Mapping[str, Tool],
    max_rounds: int | None,
    hooks: LoopHooks,
) -> LoopResult:
    """
    Answer a conversation, letting the model call tools until it gives a final answer

    Args:
        messages (list[Message]): conversation, system prompt first
        tools (Mapping[str, Tool]): tools the model may call
        max_rounds (int | None): tool rounds allowed (None: no limit; budget and repeat checks still apply)
        hooks (LoopHooks): generation and progress callbacks
    Returns:
        LoopResult: final answer and tool outcomes
    """
    state = LoopState(list(messages))
    while True:
        state.rounds += 1
        hooks.on_round()
        hooks.on_round_number(state.rounds, 0 if max_rounds is None else max_rounds + 1)
        reply = as_reply(hooks.generate(state.conversation))
        calls = reply_calls(reply)
        if hooks.cancelled():
            return LoopResult(final_answer(reply.text), state.outcomes)
        if not calls:
            result = finish(state, reply, hooks)
            if result is not None:
                return result
            continue
        note = early_stop(state, calls, max_rounds, hooks)
        if note is not None:
            return LoopResult(final_answer(reply.text, note), state.outcomes, exhausted=True)
        round_outcomes = run_round(tools, calls, hooks, state.taint)
        if hooks.cancelled():
            return LoopResult(final_answer(reply.text), state.outcomes)
        for outcome in round_outcomes:
            hooks.on_outcome(outcome)
        state.outcomes.extend(round_outcomes)
        state.taint = taint_of(tools, round_outcomes, state.taint)
        state.conversation += round_messages(reply, calls, round_outcomes)
