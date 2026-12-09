"""Tool protocol parsing and the tool loop, with a scripted model."""

import threading
import time

from controllers.assistant.approval import (
    APPROVED,
    DECLINED,
    DECLINED_RESULT,
    ApprovalError,
    ApprovalGate,
    Decision,
)
from controllers.assistant.loop import (
    EDITED_NOTE,
    REPEAT_NOTE,
    ROUNDS_EXHAUSTED_NOTE,
    LoopHooks,
    Message,
    run_tool_loop,
)
from controllers.assistant.protocol import (
    INVALID_CALL_NAME,
    ModelReply,
    ToolCall,
    parse_tool_calls,
    strip_tool_blocks,
    visible_text,
)
from controllers.assistant.registry import (
    Tool,
    ToolArgs,
    ToolError,
    ToolOutcome,
    ToolParam,
    always_taints,
    execute,
)

GATE_WAIT_SECONDS = 5.0
POLL_STEP_SECONDS = 0.01
SEARCH_CALL = '```tool\n{"name": "echo", "arguments": {"word": "hi"}}\n```'


def echo(args: ToolArgs) -> str:
    """
    Return the word argument

    Args:
        args (ToolArgs): word
    Returns:
        str: the word
    """
    return f"echo:{args.required_text('word')}"


def failing(args: ToolArgs) -> str:
    """
    Always refuse

    Args:
        args (ToolArgs): unused
    Returns:
        str: never
    Raises:
        ToolError: always
    """
    raise ToolError("nope")


TOOLS: dict[str, Tool] = {
    "echo": Tool("echo", "Echo a word.", echo, (ToolParam("word", "string", "word", required=True),)),
    "fail": Tool("fail", "Fail.", failing),
}


def scripted(answers: list[str], seen: list[list[Message]]) -> LoopHooks:
    """
    Hooks whose model returns the given answers in order

    Args:
        answers (list[str]): answers, one per call
        seen (list[list[Message]]): receives each conversation sent
    Returns:
        LoopHooks: hooks
    """
    queue = list(answers)

    def generate(conversation: list[Message]) -> str:
        seen.append(list(conversation))
        return queue.pop(0)

    return LoopHooks(generate=generate)


def test_parse_reads_calls_in_order_and_flags_invalid_json() -> None:
    """
    Parse every tool block; a broken one becomes an invalid call
    """
    text = f"Let me look.\n{SEARCH_CALL}\n```tool\n{{not json}}\n```"
    calls = parse_tool_calls(text)
    assert [call.name for call in calls] == ["echo", INVALID_CALL_NAME]
    assert calls[0].arguments == {"word": "hi"}
    assert calls[1].error is not None


def test_visible_text_hides_unfinished_blocks() -> None:
    """
    Hide a tool block while it streams, and strip complete ones
    """
    assert visible_text('Searching…\n```tool\n{"name": "ec') == "Searching…"
    assert strip_tool_blocks(f"Before\n{SEARCH_CALL}\nAfter") == "Before\n\nAfter"


HARMONY_GENERIC = (
    'Searching.<|start|>assistant<|channel|>commentary to=tool{\n"name": "echo",\n'
    '"arguments": {"word": "hi", "nested": {"a": 1}}\n}<|call|>'
)
HARMONY_NAMED = '<|channel|>commentary to=functions.echo <|constrain|>json<|message|>{"word": "yo"}<|call|>'


def test_native_harmony_calls_are_parsed_and_hidden() -> None:
    """
    Read gpt-oss native calls (generic and functions.<name>) as tool calls, never show their tokens
    """
    calls = parse_tool_calls(f"{HARMONY_GENERIC}\n{HARMONY_NAMED}")
    assert [(call.name, call.arguments) for call in calls] == [
        ("echo", {"word": "hi", "nested": {"a": 1}}),
        ("echo", {"word": "yo"}),
    ]
    assert strip_tool_blocks(HARMONY_GENERIC) == "Searching."
    assert visible_text(HARMONY_GENERIC) == "Searching."
    assert strip_tool_blocks("<|channel|>analysis<|message|>think<|end|><|channel|>final<|message|>Done.") == "Done."


def test_results_written_by_the_model_are_dropped() -> None:
    """
    Cut tool results the model made up, and ignore calls written after them
    """
    text = f"Looking.\n--- Tool results ---\n{{\"files\": []}}\n{SEARCH_CALL}"
    assert parse_tool_calls(text) == []
    assert strip_tool_blocks(text) == "Looking."
    assert visible_text(text) == "Looking."


def test_loop_runs_native_harmony_calls() -> None:
    """
    Run a harmony call like a fenced one instead of returning it as the answer
    """
    seen: list[list[Message]] = []
    result = run_tool_loop([], TOOLS, 3, scripted([HARMONY_NAMED, "Final."], seen))
    assert result.answer == "Final."
    assert [outcome.name for outcome in result.outcomes] == ["echo"]


def test_execute_reports_unknown_tools_missing_args_and_tool_errors() -> None:
    """
    Turn every expected failure into an error outcome the model can read
    """
    assert not execute(TOOLS, "nothing", {}).ok
    missing = execute(TOOLS, "echo", {})
    assert not missing.ok and "word" in missing.result
    refused = execute(TOOLS, "fail", {})
    assert refused == ToolOutcome("fail", {}, False, "nope")


def test_loop_runs_tools_and_feeds_results_back() -> None:
    """
    Run the call, send its result, return the final answer and the outcomes
    """
    seen: list[list[Message]] = []
    result = run_tool_loop([], TOOLS, 3, scripted([SEARCH_CALL, "The word is hi."], seen))
    assert result.answer == "The word is hi."
    assert [outcome.result for outcome in result.outcomes] == ["echo:hi"]
    results_message = seen[1][-1]["content"][0]["text"]  # type: ignore[index]
    assert "echo:hi" in results_message


def test_loop_stops_at_the_round_limit() -> None:
    """
    Take the answer as is, with a note, once the round limit is reached
    """
    result = run_tool_loop([], TOOLS, 1, scripted([SEARCH_CALL, f"Again\n{SEARCH_CALL}"], []))
    assert result.answer.startswith("Again")
    assert ROUNDS_EXHAUSTED_NOTE in result.answer
    assert len(result.outcomes) == 1


def test_loop_without_tools_is_one_plain_generation() -> None:
    """
    Make a single call when no round is allowed
    """
    seen: list[list[Message]] = []
    result = run_tool_loop([], {}, 0, scripted(["Plain answer"], seen))
    assert result.answer == "Plain answer" and len(seen) == 1


def test_declined_calls_are_reported_not_run() -> None:
    """
    Run approved calls only; declined ones come back as declined
    """
    asked: list[list[str]] = []
    hooks = scripted([f"{SEARCH_CALL}\n{SEARCH_CALL.replace('hi', 'yo')}", "Done."], [])

    def approve(calls: list[ToolCall]) -> list[Decision]:
        asked.append([call.name for call in calls])
        return [APPROVED, DECLINED]

    hooks.approve = approve
    hooks.asks = lambda name: True
    result = run_tool_loop([], TOOLS, 2, hooks)
    assert asked == [["echo", "echo"]]
    assert [outcome.result for outcome in result.outcomes] == ["echo:hi", DECLINED_RESULT]


def test_unknown_tools_are_not_asked() -> None:
    """
    Skip approval for calls that cannot run (they report their error)
    """
    hooks = scripted(['```tool\n{"name": "nothing"}\n```', "Done."], [])
    asked: list[int] = []

    def approve(calls: list[ToolCall]) -> list[Decision]:
        asked.append(len(calls))
        return []

    hooks.approve = approve
    hooks.asks = lambda name: True
    result = run_tool_loop([], TOOLS, 2, hooks)
    assert asked == [] and "Unknown tool" in result.outcomes[0].result


def test_gate_times_out_and_rejects_bad_decisions() -> None:
    """
    Decline everything after the timeout; refuse decisions with nothing pending
    """
    gate = ApprovalGate(timeout=0.01)
    assert gate.request([ToolCall("echo", {})]) == [DECLINED]
    try:
        gate.decide([APPROVED])
    except ApprovalError:
        return
    raise AssertionError("A decision with nothing pending was accepted.")


def test_gate_auto_approves_rest_of_answer() -> None:
    """
    Approve later calls without asking once the user chose auto until the end of the answer
    """
    gate = ApprovalGate(timeout=GATE_WAIT_SECONDS)
    answer: list[list[Decision]] = []
    waiter = threading.Thread(target=lambda: answer.append(gate.request([ToolCall("echo", {})])))
    waiter.start()
    while not gate.pending():
        time.sleep(POLL_STEP_SECONDS)
    gate.decide([APPROVED], auto_approve_rest=True)
    waiter.join(timeout=GATE_WAIT_SECONDS)
    assert answer == [[APPROVED]]
    assert gate.request([ToolCall("echo", {}), ToolCall("echo", {})]) == [APPROVED, APPROVED]
    assert gate.pending() == []


def test_only_tools_set_to_ask_wait_for_approval() -> None:
    """
    Run calls to auto tools at once; ask only for tools set to ask first
    """
    asked: list[list[str]] = []
    hooks = scripted([f"{SEARCH_CALL}\n" + '```tool\n{"name": "fail"}\n```', "Done."], [])

    def approve(calls: list[ToolCall]) -> list[Decision]:
        asked.append([call.name for call in calls])
        return [DECLINED] * len(calls)

    hooks.approve = approve
    hooks.asks = lambda name: name == "fail"
    result = run_tool_loop([], TOOLS, 2, hooks)
    assert asked == [["fail"]]
    assert [outcome.result for outcome in result.outcomes] == ["echo:hi", DECLINED_RESULT]


def test_edited_arguments_replace_the_model_ones() -> None:
    """
    Run an approved call with the user's edits, dropping undeclared and empty arguments
    """
    hooks = scripted([SEARCH_CALL, "Done."], [])
    hooks.approve = lambda calls: [Decision(True, {"word": "edited", "extra": "x", "empty": ""})]
    hooks.asks = lambda name: True
    result = run_tool_loop([], TOOLS, 2, hooks)
    outcome = result.outcomes[0]
    assert outcome.arguments == {"word": "edited"}
    assert outcome.result == f"{EDITED_NOTE}\necho:edited"


WEB_TOOLS: dict[str, Tool] = {
    "web": Tool("web", "Read a page.", echo, (ToolParam("word", "string", "word"),), taints=always_taints),
    "save": Tool("save", "Change data.", echo, (ToolParam("word", "string", "word"),), writes=True),
}


def test_writes_after_outside_content_always_ask() -> None:
    """
    Ask before a write that follows a call bringing outside content, even when the write runs automatically
    """
    web_call = '```tool\n{"name": "web", "arguments": {"word": "page"}}\n```'
    save_call = '```tool\n{"name": "save", "arguments": {"word": "x"}}\n```'
    asked: list[ToolCall] = []

    def approve(calls: list[ToolCall]) -> list[Decision]:
        asked.extend(calls)
        return [APPROVED] * len(calls)

    hooks = scripted([save_call, web_call, save_call, "Done."], [])
    hooks.approve = approve
    run_tool_loop([], WEB_TOOLS, 4, hooks)
    assert [call.name for call in asked] == ["save"]
    assert asked[0].reason is not None and "web(" in asked[0].reason


def test_auto_approval_does_not_cover_forced_calls() -> None:
    """
    Keep asking for calls carrying a reason after the user chose auto until the end of the answer
    """
    gate = ApprovalGate(timeout=0.01)
    gate._auto_approve = True
    assert gate.request([ToolCall("save", {})]) == [APPROVED]
    assert gate.request([ToolCall("save", {}, reason="read a page")]) == [DECLINED]


def test_native_replies_skip_text_parsing() -> None:
    """
    Run native calls and ignore tool blocks written in the text of a native reply
    """
    replies: list[ModelReply] = [
        ModelReply(SEARCH_CALL, [ToolCall("echo", {"word": "native"}, id="c1")]),
        ModelReply("Done.", []),
    ]
    seen: list[list[Message]] = []

    def generate(conversation: list[Message]) -> ModelReply:
        seen.append(list(conversation))
        return replies.pop(0)

    result = run_tool_loop([], TOOLS, 2, LoopHooks(generate=generate))
    assert [outcome.result for outcome in result.outcomes] == ["echo:native"]
    assert seen[1][-1]["role"] == "tool"


def echo_call(word: str) -> str:
    """
    Text of one echo tool block

    Args:
        word (str): argument
    Returns:
        str: tool block
    """
    return f'```tool\n{{"name": "echo", "arguments": {{"word": "{word}"}}}}\n```'


def test_no_round_limit_until_the_final_answer() -> None:
    """
    Run as many rounds as the model needs when no limit is given
    """
    hooks = scripted([echo_call(f"w{index}") for index in range(12)] + ["Done."], [])
    result = run_tool_loop([], TOOLS, None, hooks)
    assert result.answer == "Done." and len(result.outcomes) == 12 and not result.exhausted


def test_repeated_calls_and_spent_budgets_stop_the_answer() -> None:
    """
    Stop when the model repeats the same calls, or when the budget check says so
    """
    repeating = scripted([echo_call("same")] * 5, [])
    result = run_tool_loop([], TOOLS, None, repeating)
    assert result.exhausted and result.answer.endswith(REPEAT_NOTE) and len(result.outcomes) == 2
    budgeted = scripted([echo_call(f"w{index}") for index in range(5)], [])
    checks = iter([None, "_Stopped: budget._"])
    budgeted.stop_reason = lambda: next(checks)
    result = run_tool_loop([], TOOLS, None, budgeted)
    assert result.exhausted and result.answer.endswith("_Stopped: budget._") and len(result.outcomes) == 1


def test_self_check_keeps_or_replaces_the_answer() -> None:
    """
    Review an answer that used tools once: OK keeps it, a rewrite replaces it; no review without tools
    """
    seen: list[list[Message]] = []
    confirmed = scripted([SEARCH_CALL, "Hi.", "OK"], seen)
    confirmed.review_prompt = "Check it."
    assert run_tool_loop([], TOOLS, None, confirmed).answer == "Hi."
    assert seen[-1][-1]["content"][0]["text"] == "Check it."  # type: ignore[index]
    corrected = scripted([SEARCH_CALL, "Hi.", "Hi, with the missing part."], [])
    corrected.review_prompt = "Check it."
    assert run_tool_loop([], TOOLS, None, corrected).answer == "Hi, with the missing part."
    plain = scripted(["Just text."], [])
    plain.review_prompt = "Check it."
    assert run_tool_loop([], TOOLS, None, plain).answer == "Just text."
