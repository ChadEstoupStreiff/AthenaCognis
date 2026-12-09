"""You tools: lasting facts the assistant keeps about the user across conversations."""

import json
import uuid
from dataclasses import asdict, dataclass
from datetime import date

from controllers.assistant.registry import Tool, ToolArgs, ToolError, ToolParam
from db import get_db
from db.models import StockPile

MEMORY_KEY = "assistant_memory"
MAX_MEMORIES = 200
MAX_MEMORY_CHARS = 500
ID_LENGTH = 8


@dataclass(frozen=True)
class Memory:
    """One remembered fact."""

    id: str
    text: str
    saved: str


def load_memories() -> list[Memory]:
    """
    Read every remembered fact

    Returns:
        list[Memory]: facts, oldest first (empty when none or unreadable)
    """
    with get_db() as db:
        row = db.get(StockPile, MEMORY_KEY)
        raw = row.value if row is not None else "[]"
    try:
        items = json.loads(raw)
    except json.JSONDecodeError:
        return []
    return [Memory(str(item["id"]), str(item["text"]), str(item.get("saved", ""))) for item in items if isinstance(item, dict) and "id" in item and "text" in item]


def store_memories(memories: list[Memory]) -> None:
    """
    Save every remembered fact

    Args:
        memories (list[Memory]): facts
    Returns:
        None
    """
    value = json.dumps([asdict(memory) for memory in memories], ensure_ascii=False)
    with get_db() as db:
        row = db.get(StockPile, MEMORY_KEY)
        if row is None:
            db.add(StockPile(key=MEMORY_KEY, value=value))
        else:
            row.value = value
        db.commit()


def remember(args: ToolArgs) -> dict[str, str]:
    """
    Save a fact about the user for later conversations

    Args:
        args (ToolArgs): text
    Returns:
        dict[str, str]: saved fact with its id
    Raises:
        ToolError: when too long, already known or memory is full
    """
    text = args.required_text("text")
    if len(text) > MAX_MEMORY_CHARS:
        raise ToolError(f"Keep memories under {MAX_MEMORY_CHARS} characters.")
    memories = load_memories()
    if any(memory.text.lower() == text.lower() for memory in memories):
        raise ToolError("This is already remembered.")
    if len(memories) >= MAX_MEMORIES:
        raise ToolError(f"Memory is full ({MAX_MEMORIES} facts); forget outdated ones first.")
    memory = Memory(uuid.uuid4().hex[:ID_LENGTH], text, date.today().isoformat())
    store_memories([*memories, memory])
    return asdict(memory)


def recall(args: ToolArgs) -> list[dict[str, str]] | str:
    """
    List remembered facts, optionally those containing a text

    Args:
        args (ToolArgs): query
    Returns:
        list[dict[str, str]] | str: facts, or a note when there are none
    """
    query = (args.text("query") or "").lower()
    found = [asdict(memory) for memory in load_memories() if query in memory.text.lower()]
    if found:
        return found
    return f"Nothing remembered about '{query}'." if query else "Nothing remembered yet."


def forget(args: ToolArgs) -> str:
    """
    Delete a remembered fact

    Args:
        args (ToolArgs): id
    Returns:
        str: confirmation
    Raises:
        ToolError: when the id is unknown
    """
    memory_id = args.required_text("id")
    memories = load_memories()
    kept = [memory for memory in memories if memory.id != memory_id]
    if len(kept) == len(memories):
        raise ToolError(f"No memory with id '{memory_id}'. Use recall to list them.")
    store_memories(kept)
    return f"Forgot {memory_id}."


MEMORY_TOOLS = (
    Tool(
        "remember",
        "Save a lasting fact about the user for later conversations (deadline, preference, ongoing work). "
        "Only facts the user shares or confirms; one fact per call.",
        remember,
        (ToolParam("text", "string", f"the fact, one sentence (at most {MAX_MEMORY_CHARS} characters)", required=True),),
        group="profile",
    ),
    Tool(
        "recall",
        "List what you remembered about the user in past conversations. Call it when past context may matter.",
        recall,
        (ToolParam("query", "string", "only facts containing this text (default: all)"),),
        group="profile",
    ),
    Tool(
        "forget",
        "Delete a remembered fact that is wrong or outdated.",
        forget,
        (ToolParam("id", "string", "memory id from recall", required=True),),
        group="profile",
    ),
)
