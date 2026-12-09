"""Branch a conversation: a copy of the messages before one of them, to send an edited version."""

import uuid
from datetime import datetime

from db import get_db
from db.models import ChatMessage, ChatSession

BRANCH_SUFFIX = " (edited)"
COPIED_SESSION_FIELDS = ("description", "auto_title", "ai_type", "model")
KEPT_IDENTITY = ("id", "session_id")


class ForkError(LookupError):
    """Raised when the conversation or the message to branch from does not exist."""


def fork_chat(session_id: str, message_id: str) -> str:
    """
    Create a conversation holding the messages before one message (that message and the later ones left out)

    Args:
        session_id (str): conversation to branch
        message_id (str): first message left out (the one being edited)
    Returns:
        str: id of the new conversation
    Raises:
        ForkError: when the conversation or the message does not exist
    """
    with get_db() as db:
        source = db.get(ChatSession, session_id)
        if source is None:
            raise ForkError(f"No conversation {session_id}.")
        messages = db.query(ChatMessage).filter(ChatMessage.session_id == session_id).order_by(ChatMessage.date).all()
        ids = [message.id for message in messages]
        if message_id not in ids:
            raise ForkError(f"No message {message_id} in this conversation.")
        kept = messages[: ids.index(message_id)]
        new_ids = {str(message.id): str(uuid.uuid4()) for message in kept}
        summary_until = new_ids.get(str(source.summary_until))
        branch = ChatSession(
            title=f"{source.title}{BRANCH_SUFFIX}",
            date=datetime.now(),
            history_summary=source.history_summary if summary_until else None,
            summary_until=summary_until,
            **{name: getattr(source, name) for name in COPIED_SESSION_FIELDS},
        )
        db.add(branch)
        db.flush()
        for message in kept:
            columns = {
                column.name: getattr(message, column.name)
                for column in ChatMessage.__table__.columns
                if column.name not in KEPT_IDENTITY
            }
            db.add(ChatMessage(id=new_ids[str(message.id)], session_id=branch.id, **columns))
        db.commit()
        return str(branch.id)
