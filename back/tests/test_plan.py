"""Plan mode: set_plan is always reviewed by the user, update_plan marks progress."""

import pytest

from controllers.assistant.approval import Decision
from controllers.assistant.loop import LoopHooks, run_tool_loop
from controllers.assistant.plan import PLAN_REVIEW_REASON, PlanBoard
from controllers.assistant.protocol import ToolCall
from controllers.assistant.registry import ToolArgs, ToolError

SET_PLAN = '```tool\n{"name": "set_plan", "arguments": {"steps": ["Find the file", "Summarize it"]}}\n```'
UPDATE = '```tool\n{"name": "update_plan", "arguments": {"step": 1, "status": "done", "note": "found"}}\n```'


def test_plan_is_reviewed_even_in_auto_mode_and_follows_the_edit() -> None:
    """
    Ask for set_plan whatever its mode, apply the steps as the user edited them, then track progress
    """
    board = PlanBoard()
    tools = {tool.name: tool for tool in board.tools()}
    asked: list[ToolCall] = []
    answers = [SET_PLAN, UPDATE, "Done."]

    def approve(calls: list[ToolCall]) -> list[Decision]:
        asked.extend(calls)
        return [Decision(True, {"steps": ["Find the budget file", "Summarize it", "Email Ada"]})]

    hooks = LoopHooks(generate=lambda conversation: answers.pop(0), approve=approve)
    run_tool_loop([], tools, None, hooks)
    assert [call.name for call in asked] == ["set_plan"] and asked[0].reason == PLAN_REVIEW_REASON
    assert [(step["text"], step["status"]) for step in board.view()] == [
        ("Find the budget file", "done"),
        ("Summarize it", "pending"),
        ("Email Ada", "pending"),
    ]
    assert board.view()[0]["note"] == "found"


def test_plan_updates_are_checked() -> None:
    """
    Refuse updates without a plan, unknown steps and statuses, empty plans
    """
    board = PlanBoard()
    with pytest.raises(ToolError, match="set_plan first"):
        board.update_step(ToolArgs({"step": 1, "status": "done"}))
    with pytest.raises(ToolError, match="Give the steps"):
        board.set_steps(ToolArgs({"steps": []}))
    board.set_steps(ToolArgs({"steps": ["One"]}))
    with pytest.raises(ToolError, match="status must be"):
        board.update_step(ToolArgs({"step": 1, "status": "finished"}))
