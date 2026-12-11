"""Add columns declared in the models but missing from existing tables."""

import logging
import re
import uuid

from sqlalchemy import Engine, Index, String, inspect, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from sqlalchemy.schema import Column, CreateColumn

from controllers.contact_emails import set_emails
from controllers.mail.parser import thread_root_of
from db.models import Base, Contact

MAIL_TABLE = "mail_message"
FLAG_TABLE = "mail_activity_flag"
LEGACY_ACTIVITY_COLUMN = "is_activity"
CALENDAR_TABLE = "CalendarRecord"
CALENDAR_PROJECT_TABLE = "calendar_project"
# Dialects whose VARCHAR length is enforced and can be changed with MODIFY COLUMN.
WIDENABLE_DIALECTS = ("mysql", "mariadb")
# Separators of several addresses typed in the single legacy contact email field.
LEGACY_EMAIL_SEPARATOR = re.compile(r"[,;\s]+")

logger = logging.getLogger(__name__)


def missing_columns(engine: Engine) -> list[tuple[str, Column[object]]]:
    """
    List model columns absent from their existing table (new tables are skipped)

    Args:
        engine (Engine): database engine
    Returns:
        list[tuple[str, Column[object]]]: (table name, column) pairs
    """
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    missing: list[tuple[str, Column[object]]] = []
    for table in Base.metadata.sorted_tables:
        if table.name not in tables:
            continue
        present = {column["name"] for column in inspector.get_columns(table.name)}
        missing.extend(
            (table.name, column)
            for column in table.columns
            if column.name not in present
        )
    return missing


def add_missing_columns(engine: Engine) -> list[str]:
    """
    ALTER existing tables to add new nullable or server-defaulted columns

    Args:
        engine (Engine): database engine
    Returns:
        list[str]: "table.column" added
    Raises:
        ValueError: when a missing column is NOT NULL without server default
    """
    added: list[str] = []
    with engine.begin() as connection:
        for table_name, column in missing_columns(engine):
            if not column.nullable and column.server_default is None:
                raise ValueError(
                    f"Cannot add {table_name}.{column.name}: NOT NULL without server default."
                )
            table = engine.dialect.identifier_preparer.quote(table_name)
            definition = CreateColumn(column).compile(dialect=engine.dialect)
            connection.execute(text(f"ALTER TABLE {table} ADD COLUMN {definition}"))
            added.append(f"{table_name}.{column.name}")
            logger.info("Added column %s.%s", table_name, column.name)
    return added


def missing_indexes(engine: Engine) -> list[Index]:
    """
    List model indexes absent from their existing table (new tables are skipped)

    Args:
        engine (Engine): database engine
    Returns:
        list[Index]: indexes to create
    """
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    missing: list[Index] = []
    for table in Base.metadata.sorted_tables:
        if table.name not in tables:
            continue
        present = {index["name"] for index in inspector.get_indexes(table.name)}
        missing.extend(index for index in table.indexes if index.name not in present)
    return missing


def add_missing_indexes(engine: Engine) -> list[str]:
    """
    CREATE the indexes declared in the models but missing from existing tables

    Args:
        engine (Engine): database engine
    Returns:
        list[str]: names of the created indexes
    """
    created: list[str] = []
    for index in missing_indexes(engine):
        try:
            with engine.begin() as connection:
                index.create(bind=connection)
        except OperationalError as error:
            logger.warning("Could not create index %s: %s", index.name, error)
            continue
        created.append(str(index.name))
        logger.info("Created index %s", index.name)
    return created


def migrate_activity_flags(engine: Engine) -> int:
    """
    Turn the legacy mail_message.is_activity column into flag history, then drop it

    Legacy flags become one flag at the message date (past activity, no longer
    flagged today).

    Args:
        engine (Engine): database engine (run after create_all and add_missing_columns)
    Returns:
        int: legacy flags converted
    """
    present = {column["name"] for column in inspect(engine).get_columns(MAIL_TABLE)}
    if LEGACY_ACTIVITY_COLUMN not in present:
        return 0
    with engine.begin() as connection:
        rows = connection.execute(
            text(
                f"SELECT id, date FROM {MAIL_TABLE} WHERE {LEGACY_ACTIVITY_COLUMN} = 1"
            )
        ).all()
        for message_id, date in rows:
            connection.execute(
                text(
                    f"INSERT INTO {FLAG_TABLE} (id, message_id, flagged_at) "
                    "VALUES (:id, :message_id, :flagged_at)"
                ),
                {"id": str(uuid.uuid4()), "message_id": message_id, "flagged_at": date},
            )
        connection.execute(
            text(f"ALTER TABLE {MAIL_TABLE} DROP COLUMN {LEGACY_ACTIVITY_COLUMN}")
        )
    logger.info("Converted %d legacy activity flags", len(rows))
    return len(rows)


def backfill_thread_roots(engine: Engine) -> int:
    """
    Fill mail_message.thread_root of messages stored before the column existed

    Args:
        engine (Engine): database engine (run after add_missing_columns)
    Returns:
        int: messages filled
    """
    with engine.begin() as connection:
        rows = connection.execute(
            text(
                f"SELECT id, message_id, thread_refs FROM {MAIL_TABLE} "
                "WHERE thread_root IS NULL "
                "AND (message_id IS NOT NULL OR thread_refs IS NOT NULL)"
            )
        ).all()
        updates = [
            {"id": row_id, "root": root}
            for row_id, message_id, refs in rows
            if (root := thread_root_of(message_id, refs)) is not None
        ]
        if updates:
            connection.execute(
                text(f"UPDATE {MAIL_TABLE} SET thread_root = :root WHERE id = :id"),
                updates,
            )
    if updates:
        logger.info("Filled the conversation of %d messages", len(updates))
    return len(updates)


def migrate_calendar_projects(engine: Engine) -> int:
    """
    Copy the single project of each time entry into its project links (once per entry)

    Args:
        engine (Engine): database engine (run after create_all)
    Returns:
        int: entries linked
    """
    with engine.begin() as connection:
        result = connection.execute(
            text(
                f"INSERT INTO {CALENDAR_PROJECT_TABLE} (calendar_id, project) "
                f"SELECT id, project FROM {CALENDAR_TABLE} "
                "WHERE project IS NOT NULL AND id NOT IN "
                f"(SELECT calendar_id FROM {CALENDAR_PROJECT_TABLE})"
            )
        )
    linked = int(result.rowcount or 0)
    if linked:
        logger.info("Linked %d time entries to their project", linked)
    return linked


def migrate_contact_emails(engine: Engine) -> int:
    """
    Split contact email fields holding several addresses into a primary and extra emails

    Args:
        engine (Engine): database engine (run after create_all)
    Returns:
        int: contacts split
    """
    with Session(engine) as session:
        contacts = session.query(Contact).filter(Contact.email.isnot(None)).all()
        split = [contact for contact in contacts if LEGACY_EMAIL_SEPARATOR.search((contact.email or "").strip())]
        for contact in split:
            set_emails(session, contact, LEGACY_EMAIL_SEPARATOR.split(contact.email or ""))
        session.commit()
    if split:
        logger.info("Split the email field of %d contacts", len(split))
    return len(split)


def narrow_string_columns(engine: Engine) -> list[tuple[str, Column[object]]]:
    """
    List string columns stored shorter than the model declares (model widened since)

    Args:
        engine (Engine): database engine
    Returns:
        list[tuple[str, Column[object]]]: (table name, model column) pairs to widen
    """
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    narrow: list[tuple[str, Column[object]]] = []
    for table in Base.metadata.sorted_tables:
        if table.name not in tables:
            continue
        stored = {column["name"]: column["type"] for column in inspector.get_columns(table.name)}
        for column in table.columns:
            wanted = getattr(column.type, "length", None)
            current = getattr(stored.get(column.name), "length", None)
            if isinstance(column.type, String) and wanted and current and current < wanted:
                narrow.append((table.name, column))
    return narrow


def widen_string_columns(engine: Engine) -> list[str]:
    """
    ALTER string columns to the length the model declares (MySQL/MariaDB only)

    Args:
        engine (Engine): database engine
    Returns:
        list[str]: "table.column" widened
    """
    if engine.dialect.name not in WIDENABLE_DIALECTS:
        return []
    widened: list[str] = []
    with engine.begin() as connection:
        for table_name, column in narrow_string_columns(engine):
            table = engine.dialect.identifier_preparer.quote(table_name)
            definition = CreateColumn(column).compile(dialect=engine.dialect)
            connection.execute(text(f"ALTER TABLE {table} MODIFY COLUMN {definition}"))
            widened.append(f"{table_name}.{column.name}")
            logger.info("Widened column %s.%s", table_name, column.name)
    return widened


# MySQL text types from smallest to largest.
TEXT_SIZES = ("TINYTEXT", "TEXT", "MEDIUMTEXT", "LONGTEXT")


def text_size(type_name: str) -> int:
    """
    Rank of a MySQL text type by capacity

    Args:
        type_name (str): compiled type, e.g. "MEDIUMTEXT"
    Returns:
        int: rank, -1 when not a text type
    """
    name = type_name.upper().split("(")[0].strip()
    return TEXT_SIZES.index(name) if name in TEXT_SIZES else -1


def small_text_columns(engine: Engine) -> list[tuple[str, Column[object]]]:
    """
    List text columns stored smaller than the model declares (e.g. TEXT for a MEDIUMTEXT model)

    Args:
        engine (Engine): database engine
    Returns:
        list[tuple[str, Column[object]]]: (table name, model column) pairs to enlarge
    """
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    small: list[tuple[str, Column[object]]] = []
    for table in Base.metadata.sorted_tables:
        if table.name not in tables:
            continue
        stored = {column["name"]: str(column["type"]) for column in inspector.get_columns(table.name)}
        for column in table.columns:
            wanted = text_size(str(column.type.compile(dialect=engine.dialect)))
            current = text_size(stored.get(column.name, ""))
            if current != -1 and wanted > current:
                small.append((table.name, column))
    return small


def enlarge_text_columns(engine: Engine) -> list[str]:
    """
    ALTER text columns to the larger text type the model declares (MySQL/MariaDB only)

    Args:
        engine (Engine): database engine
    Returns:
        list[str]: "table.column" enlarged
    """
    if engine.dialect.name not in WIDENABLE_DIALECTS:
        return []
    enlarged: list[str] = []
    with engine.begin() as connection:
        for table_name, column in small_text_columns(engine):
            table = engine.dialect.identifier_preparer.quote(table_name)
            definition = CreateColumn(column).compile(dialect=engine.dialect)
            connection.execute(text(f"ALTER TABLE {table} MODIFY COLUMN {definition}"))
            enlarged.append(f"{table_name}.{column.name}")
            logger.info("Enlarged text column %s.%s", table_name, column.name)
    return enlarged
