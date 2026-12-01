"""Widening string columns declared longer in the models than in the database."""

from sqlalchemy import create_engine, text

from db.migrate import narrow_string_columns, widen_string_columns


def test_narrow_columns_are_detected_and_sqlite_is_left_alone() -> None:
    """
    Detect ChatMessage.user stored as VARCHAR(32); skip ALTER on SQLite
    """
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(
            text(
                'CREATE TABLE "ChatMessage" (id VARCHAR(255) PRIMARY KEY, session_id VARCHAR(255), '
                "date DATETIME NOT NULL, user VARCHAR(32) NOT NULL, files TEXT, calendar TEXT, "
                "content TEXT NOT NULL, tools TEXT)"
            )
        )
    narrow = [(table, column.name) for table, column in narrow_string_columns(engine)]
    assert ("ChatMessage", "user") in narrow
    assert widen_string_columns(engine) == []
