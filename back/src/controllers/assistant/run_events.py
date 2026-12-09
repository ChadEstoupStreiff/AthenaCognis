"""Live state of an answer as server-sent events: a message each time it changes, then the end."""

import asyncio
import json
from collections.abc import AsyncIterator, Callable, Mapping

NOT_RUNNING = "not_running"
POLL_SECONDS = 0.15
HEARTBEAT_SECONDS = 15.0
# How long to wait for an answer that was just asked for to start.
START_WAIT_SECONDS = 4.0
KEEPALIVE = ": keepalive\n\n"

RunState = Mapping[str, object]


def event(state: RunState) -> str:
    """
    Encode one state as a server-sent event

    Args:
        state (RunState): run state
    Returns:
        str: "data: <json>" block
    """
    return f"data: {json.dumps(state, default=str)}\n\n"


async def run_events(read_state: Callable[[], RunState], wait_for_start: bool = False) -> AsyncIterator[str]:
    """
    Stream the state of an answer: every change, a heartbeat when idle, and the final "not running"

    Args:
        read_state (Callable[[], RunState]): reads the current state
        wait_for_start (bool): keep listening a few seconds when nothing runs yet (message just sent)
    Returns:
        AsyncIterator[str]: event blocks
    """
    last = ""
    seen_running = False
    waited = 0.0
    idle = 0.0
    while True:
        state = read_state()
        encoded = event(state)
        if encoded != last:
            yield encoded
            last, idle = encoded, 0.0
        elif idle >= HEARTBEAT_SECONDS:
            yield KEEPALIVE
            idle = 0.0
        if state.get("state") != NOT_RUNNING:
            seen_running = True
        elif seen_running or not wait_for_start or waited >= START_WAIT_SECONDS:
            return
        else:
            waited += POLL_SECONDS
        await asyncio.sleep(POLL_SECONDS)
        idle += POLL_SECONDS
