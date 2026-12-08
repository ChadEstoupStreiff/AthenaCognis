"""One daemon running the time-based notification checks (deadlines, meetings, health, digest)."""

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy.exc import SQLAlchemyError

from controllers.activity.generation_schedule import read_zone
from controllers.notifications import defaults
from controllers.notifications import events as ev
from controllers.notifications.calendar_reminders import (
    CalendarReminders,
    agenda_reader,
)
from controllers.notifications.digest import DigestClock, parse_time
from controllers.notifications.dispatcher import NotificationDispatcher, emit
from controllers.notifications.due_tasks import report_due, report_due_soon
from controllers.notifications.system_checks import DiskWatch, UpdateWatch
from controllers.update_check import UPDATE_CHECKER

TICK_SECONDS = 60
DISK_EVERY_TICKS = 60
UPDATE_EVERY_TICKS = 360
MAX_LEAD_MINUTES = 7 * 24 * 60
MAX_PERCENT = 100

SettingReader = Callable[[str], object]

logger = logging.getLogger(__name__)


def utc_now() -> datetime:
    """
    Give the current moment as naive UTC

    Args:
        None
    Returns:
        datetime: naive UTC now
    """
    return datetime.now(UTC).replace(tzinfo=None)


def read_int(read: SettingReader, key: str, fallback: int, maximum: int) -> int:
    """
    Read a whole-number setting within [0, maximum]

    Args:
        read (SettingReader): setting reader
        key (str): setting key
        fallback (int): value when unset or invalid
        maximum (int): highest accepted value
    Returns:
        int: value
    """
    value = read(key)
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or not 0 <= value <= maximum
    ):
        return fallback
    return value


@dataclass
class SchedulerState:
    """What the checks remember between ticks."""

    last_check: datetime
    tick: int = 0
    reminders: CalendarReminders = field(default_factory=CalendarReminders)
    digest: DigestClock = field(default_factory=DigestClock)
    disk: DiskWatch = field(default_factory=DiskWatch)
    update: UpdateWatch = field(default_factory=UpdateWatch)


def check_tasks(read: SettingReader, state: SchedulerState, now: datetime) -> None:
    """
    Report tasks due soon and due now since the previous tick

    Args:
        read (SettingReader): setting reader
        state (SchedulerState): scheduler memory
        now (datetime): naive UTC now
    """
    if NotificationDispatcher.is_active(ev.TASK_DUE):
        report_due(state.last_check, now, emit)
    if NotificationDispatcher.is_active(ev.TASK_DUE_SOON):
        lead = read_int(
            read,
            defaults.TASK_LEAD_KEY,
            defaults.DEFAULT_TASK_LEAD_MINUTES,
            MAX_LEAD_MINUTES,
        )
        report_due_soon(state.last_check, now, timedelta(minutes=lead), emit)


def check_calendar(read: SettingReader, state: SchedulerState, now: datetime) -> None:
    """
    Remind agenda events starting soon

    Args:
        read (SettingReader): setting reader
        state (SchedulerState): scheduler memory
        now (datetime): naive UTC now
    """
    if not NotificationDispatcher.is_active(ev.CALENDAR_EVENT_SOON):
        return
    reader = agenda_reader()
    if reader is None:
        return
    lead = read_int(
        read,
        defaults.CALENDAR_LEAD_KEY,
        defaults.DEFAULT_CALENDAR_LEAD_MINUTES,
        MAX_LEAD_MINUTES,
    )
    state.reminders.check(now, timedelta(minutes=lead), read_zone(read), reader, emit)


def check_digest(read: SettingReader, state: SchedulerState, now: datetime) -> None:
    """
    Send the morning digest when due

    Args:
        read (SettingReader): setting reader
        state (SchedulerState): scheduler memory
        now (datetime): naive UTC now
    """
    if not NotificationDispatcher.is_active(ev.DAILY_DIGEST):
        return
    fallback = parse_time(defaults.DEFAULT_DIGEST_TIME, datetime.min.time())
    digest_time = parse_time(read(defaults.DIGEST_TIME_KEY), fallback)
    state.digest.check(now, read_zone(read), digest_time, emit, read)


def check_health(read: SettingReader, state: SchedulerState) -> None:
    """
    Check disk space and GitHub updates at their own pace

    Args:
        read (SettingReader): setting reader
        state (SchedulerState): scheduler memory
    """
    if state.tick % DISK_EVERY_TICKS == 0 and NotificationDispatcher.is_active(
        ev.DISK_LOW
    ):
        threshold = read_int(
            read,
            defaults.DISK_THRESHOLD_KEY,
            defaults.DEFAULT_DISK_THRESHOLD_PERCENT,
            MAX_PERCENT,
        )
        state.disk.check(threshold, emit)
    if state.tick % UPDATE_EVERY_TICKS == 0 and NotificationDispatcher.is_active(
        ev.UPDATE_AVAILABLE
    ):
        state.update.check(UPDATE_CHECKER.status, emit)


def run_checks(read: SettingReader, state: SchedulerState, now: datetime) -> None:
    """
    Run every check once; one failing check never blocks the others

    Args:
        read (SettingReader): setting reader
        state (SchedulerState): scheduler memory
        now (datetime): naive UTC now
    """
    checks: tuple[Callable[[], None], ...] = (
        lambda: check_tasks(read, state, now),
        lambda: check_calendar(read, state, now),
        lambda: check_digest(read, state, now),
        lambda: check_health(read, state),
    )
    for check in checks:
        try:
            check()
        # get_setting raises HTTPException when the database fails.
        except (SQLAlchemyError, OSError, RuntimeError, ValueError, HTTPException):
            logger.exception("Notification check failed")
    state.last_check = now
    state.tick += 1


class NotificationScheduler:
    """Daemon thread ticking every minute (events due while stopped are not reported)."""

    thread: threading.Thread | None = None

    @classmethod
    def start(cls, read: SettingReader) -> None:
        """
        Start the scheduler thread once

        Args:
            read (SettingReader): setting reader
        """
        if cls.thread is not None and cls.thread.is_alive():
            return
        cls.thread = threading.Thread(
            target=cls.run, args=(read,), name="notification-scheduler", daemon=True
        )
        cls.thread.start()

    @classmethod
    def run(cls, read: SettingReader) -> None:
        """
        Tick forever

        Args:
            read (SettingReader): setting reader
        """
        state = SchedulerState(last_check=utc_now())
        while True:
            time.sleep(TICK_SECONDS)
            run_checks(read, state, utc_now())
