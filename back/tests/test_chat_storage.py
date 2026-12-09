"""Long chat answers: text columns large enough on MySQL, and the answer kept when its extras cannot be saved."""

from sqlalchemy.dialects import mysql

from controllers.ChatManager import ChatManager
from db.migrate import text_size
from db.models import ChatMessage


def test_chat_extras_use_a_large_text_type_on_mysql() -> None:
    """
    Store answers, tool traces, plans and reasoning as MEDIUMTEXT on MySQL (TEXT stops at 64 KB)
    """
    for name in ("content", "tools", "plan", "thinking"):
        compiled = ChatMessage.__table__.columns[name].type.compile(dialect=mysql.dialect())
        assert compiled == "MEDIUMTEXT", name
    assert text_size("TEXT") < text_size("MEDIUMTEXT") < text_size("LONGTEXT")
    assert text_size("VARCHAR(255)") == -1


def test_answer_is_kept_when_its_trace_is_too_large(monkeypatch: object) -> None:
    """
    Retry without the tool trace and thinking before giving up on the answer

    Args:
        monkeypatch (object): pytest monkeypatch
    Returns:
        None
    """
    saved: list[tuple[str, str | None, str | None]] = []

    def store(
        chat_id: str,
        user: str,
        content: str,
        files: object,
        calendars: object,
        tools: str | None,
        attachments: object = None,
        stats: object = None,
        exhausted: bool = False,
        plan: str | None = None,
        thinking: str | None = None,
    ) -> bool:
        if tools is not None:
            return False
        saved.append((user, content, thinking))
        return True

    monkeypatch.setattr(ChatManager, "_store", staticmethod(store))  # type: ignore[attr-defined]
    ChatManager._finalize("s1", "Claude - m", "The answer.", None, None, "[huge trace]", thinking="long")
    assert saved == [("Claude - m", "The answer.", None)]
