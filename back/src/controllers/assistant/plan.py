"""
Plan mode: the assistant proposes numbered steps, the user reviews them, then it works through them.

set_plan always waits for the user (who may edit, approve or decline the steps); update_plan marks
progress. The board is shown live while the answer runs and stored with it.
"""

import threading
from dataclasses import asdict, dataclass
from typing import Literal, cast

from controllers.assistant.registry import Tool, ToolArgs, ToolError, ToolParam

PlanStatus = Literal["pending", "in_progress", "done", "skipped"]
PLAN_STATUSES: tuple[PlanStatus, ...] = ("pending", "in_progress", "done", "skipped")
SET_PLAN_TOOL = "set_plan"
UPDATE_PLAN_TOOL = "update_plan"
MAX_STEPS = 20
MAX_STEP_CHARS = 300
PLAN_REVIEW_REASON = "Review the plan: edit, remove or add steps (one per line), then run it or decline it."

JsonRow = dict[str, object]


@dataclass
class PlanStep:
    """One step of the plan."""

    text: str
    status: PlanStatus = "pending"
    note: str = ""


class PlanBoard:
    """Plan of one answer, changed by the assistant's plan tools."""

    def __init__(self) -> None:
        """
        Start without a plan

        Returns:
            None
        """
        self._lock = threading.Lock()
        self._steps: list[PlanStep] = []

    def view(self) -> list[JsonRow]:
        """
        Steps for display and storage

        Returns:
            list[JsonRow]: text, status and note per step
        """
        with self._lock:
            return [asdict(step) for step in self._steps]

    def set_steps(self, args: ToolArgs) -> str:
        """
        Handler of set_plan: replace the plan (the user approved it, possibly edited)

        Args:
            args (ToolArgs): steps
        Returns:
            str: what to do next
        Raises:
            ToolError: when there is no step, too many, or a step is too long
        """
        steps = args.strings("steps")
        if not steps:
            raise ToolError("Give the steps of the plan, in order.")
        if len(steps) > MAX_STEPS:
            raise ToolError(f"Keep the plan to {MAX_STEPS} steps or fewer.")
        if any(len(step) > MAX_STEP_CHARS for step in steps):
            raise ToolError(f"Keep each step under {MAX_STEP_CHARS} characters.")
        with self._lock:
            self._steps = [PlanStep(step) for step in steps]
        numbered = "\n".join(f"{index}. {step}" for index, step in enumerate(steps, start=1))
        return f"Plan approved by the user:\n{numbered}\nWork through it in order and mark each step with update_plan."

    def update_step(self, args: ToolArgs) -> str:
        """
        Handler of update_plan: change the status of one step

        Args:
            args (ToolArgs): step (1-based), status, note
        Returns:
            str: plan after the change
        Raises:
            ToolError: when there is no plan, the step does not exist or the status is unknown
        """
        number = args.integer("step", 0)
        status = args.required_text("status")
        if status not in PLAN_STATUSES:
            raise ToolError(f"status must be one of {', '.join(PLAN_STATUSES)}.")
        with self._lock:
            if not 1 <= number <= len(self._steps):
                raise ToolError(f"No step {number}: the plan has {len(self._steps)} steps. Call set_plan first.")
            step = self._steps[number - 1]
            step.status = cast(PlanStatus, status)
            step.note = args.text("note") or step.note
            return "\n".join(f"{index}. [{item.status}] {item.text}" for index, item in enumerate(self._steps, 1))

    def tools(self) -> tuple[Tool, Tool]:
        """
        The plan tools, bound to this board

        Returns:
            tuple[Tool, Tool]: set_plan, update_plan
        """
        return (
            Tool(
                SET_PLAN_TOOL,
                "Propose the plan of this answer: short, concrete steps in order. The user reviews it before "
                "you start; call it again to revise the plan.",
                self.set_steps,
                (ToolParam("steps", "string[]", f"the steps, in order (at most {MAX_STEPS})", required=True),),
                group="conversation",
                approval_reason=PLAN_REVIEW_REASON,
            ),
            Tool(
                UPDATE_PLAN_TOOL,
                "Mark progress on the plan: a step in_progress when you start it, then done or skipped.",
                self.update_step,
                (
                    ToolParam("step", "integer", "step number (1-based)", required=True),
                    ToolParam("status", "string", "pending, in_progress, done or skipped", required=True),
                    ToolParam("note", "string", "short result or why it was skipped"),
                ),
                group="conversation",
            ),
        )
