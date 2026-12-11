"""Database engine (created once, retried until MariaDB answers) and session factory."""

import logging
import time
from functools import cache

from dotenv import dotenv_values
from sqlalchemy import Engine, create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

ENV_FILE = "/.env"
DATABASE_URL = "mysql+mysqldb://root:{password}@back_db:3306/superdiary"
RETRY_SECONDS = 5
POOL_RECYCLE_SECONDS = 3600
# Request threads (40 by default) and background job threads share the pool.
POOL_SIZE = 20
POOL_MAX_OVERFLOW = 30

logger = logging.getLogger(__name__)


def connect_engine() -> Engine:
    """
    Create the engine, retrying until the database accepts a connection

    Returns:
        Engine: connected engine
    """
    password = dotenv_values(ENV_FILE)["DATABASE_PASSWORD"]
    while True:
        engine = create_engine(
            DATABASE_URL.format(password=password),
            pool_recycle=POOL_RECYCLE_SECONDS,
            pool_pre_ping=True,
            pool_size=POOL_SIZE,
            max_overflow=POOL_MAX_OVERFLOW,
        )
        try:
            with engine.connect():
                return engine
        except OperationalError as error:
            logger.error(
                "Database connection failed: %s. Retrying in %d seconds...",
                error,
                RETRY_SECONDS,
            )
            engine.dispose()
            time.sleep(RETRY_SECONDS)


@cache
def shared_engine() -> Engine:
    """
    Return the process-wide engine, connecting on first use

    Returns:
        Engine: engine
    """
    return connect_engine()


@cache
def session_factory() -> sessionmaker[Session]:
    """
    Return the process-wide session factory bound to the shared engine

    Returns:
        sessionmaker[Session]: factory
    """
    return sessionmaker(bind=shared_engine())


class DB:
    """Access to the shared engine and its sessions."""

    def __init__(self) -> None:
        """
        Bind to the shared engine (connecting on first use)
        """
        self.engine = shared_engine()

    def get(self) -> Session:
        """
        Open a new session

        Returns:
            Session: session (close it, or use it as a context manager)
        """
        return session_factory()()


def get_db() -> Session:
    """
    Open a new session on the shared engine

    Returns:
        Session: session
    """
    return session_factory()()
