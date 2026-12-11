from sqlalchemy import create_engine, inspect, text
from sqlalchemy.pool import StaticPool

from db.migrate import add_missing_indexes
from db.models import Base

THREAD_INDEX = "ix_mail_message_thread_root"
MESSAGE_ID_INDEX = "ix_mail_message_message_id"


def test_add_missing_indexes_creates_dropped_indexes() -> None:
    """
    Create the model indexes missing from tables made before them, once

    Returns:
        None
    """
    engine = create_engine("sqlite://", poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with engine.begin() as connection:
        connection.execute(text(f"DROP INDEX {THREAD_INDEX}"))
        connection.execute(text(f"DROP INDEX {MESSAGE_ID_INDEX}"))
    created = add_missing_indexes(engine)
    assert sorted(created) == [MESSAGE_ID_INDEX, THREAD_INDEX]
    present = {index["name"] for index in inspect(engine).get_indexes("mail_message")}
    assert {THREAD_INDEX, MESSAGE_ID_INDEX} <= present
    assert add_missing_indexes(engine) == []
