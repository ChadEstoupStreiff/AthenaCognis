"""Ask-first mode: a running answer waits for the user to approve its tool calls."""

import threading
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Optional

from controllers.assistant.protocol import ToolCall

APPROVAL_TIMEOUT_SECONDS = 600.0
DECLINED_RESULT = "The user declined this call. Do not retry it; answer with what you have or ask the user."


ArgumentValue = str | int | float | bool | list[str] | None


class ApprovalError(Exception):
    """Raised when a decision arrives with nothing to decide or the wrong number of answers."""


@dataclass(frozen=True)
class Decision:
    """User's answer to one call: run it or not, with the arguments as the user edited them."""

    approved: bool
    # Replacement arguments (None = run as the model wrote it).
    arguments: Optional[dict[str, ArgumentValue]] = None


DECLINED = Decision(False)
APPROVED = Decision(True)


class ApprovalGate:
    """One pending question at a time: the generation thread waits, the API answers."""

    def __init__(self, timeout: float = APPROVAL_TIMEOUT_SECONDS) -> None:
        """
        Create an idle gate

        Args:
            timeout (float): seconds before unanswered calls count as declined
        Returns:
            None
        """
        self._timeout = timeout
        self._lock = threading.Lock()
        self._answered = threading.Event()
        self._pending: list[ToolCall] = []
        self._decisions: list[Decision] = []
        self._aborted = False
        self._auto_approve = False

    def request(self, calls: Sequence[ToolCall]) -> list[Decision]:
        """
        Wait for the user to approve or decline each call

        Args:
            calls (Sequence[ToolCall]): calls the model wants to run
        Returns:
            list[Decision]: decision per call (all declined on timeout or abort, all approved once
                auto-approved, unless a call must be asked anyway: it carries a reason)
        """
        with self._lock:
            if self._aborted:
                return [DECLINED] * len(calls)
            if self._auto_approve and all(call.reason is None for call in calls):
                return [APPROVED] * len(calls)
            self._pending = list(calls)
            self._decisions = []
            self._answered.clear()
        answered = self._answered.wait(self._timeout)
        with self._lock:
            decisions = self._decisions if answered and not self._aborted else [DECLINED] * len(calls)
            self._pending = []
            return decisions

    def decide(self, decisions: Sequence[Decision], auto_approve_rest: bool = False) -> None:
        """
        Answer the pending question

        Args:
            decisions (Sequence[Decision]): decision per pending call, in order
            auto_approve_rest (bool): approve every later call of this answer without asking
        Returns:
            None
        Raises:
            ApprovalError: when nothing is pending or the count differs
        """
        with self._lock:
            if not self._pending:
                raise ApprovalError("No tool call is waiting for approval.")
            if len(decisions) != len(self._pending):
                raise ApprovalError(f"Expected {len(self._pending)} decisions, got {len(decisions)}.")
            self._decisions = list(decisions)
            self._auto_approve = self._auto_approve or auto_approve_rest
            self._answered.set()

    def abort(self) -> None:
        """
        Release a waiting generation (cancellation): every call is declined

        Returns:
            None
        """
        with self._lock:
            self._aborted = True
            self._answered.set()

    def pending(self) -> list[dict[str, object]]:
        """
        Calls waiting for approval, for display

        Returns:
            list[dict[str, object]]: name, arguments and the reason it is asked anyway (or None) per call
        """
        with self._lock:
            return [{"name": call.name, "arguments": call.arguments, "reason": call.reason} for call in self._pending]
