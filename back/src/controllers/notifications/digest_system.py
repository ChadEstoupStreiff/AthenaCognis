"""System digest parts: background jobs, AI usage, disk and updates, text of the day."""

import logging
import shutil
from collections.abc import Callable
from datetime import datetime
from typing import cast, get_args

from sqlalchemy import func

from controllers.daily_text import DailyTextError, DailyTextKind, DailyTextLanguage
from controllers.notifications.digest_sources import ONE_DAY, DigestContext
from controllers.notifications.digest_text import BULLET, INDENT, shorten
from controllers.notifications.system_checks import BEHIND_STATE, FILES_ROOT, PERCENT
from db import get_db
from db.models import (
    AiUsage,
    DocumentTreeTask,
    JobTask,
    OCRTask,
    PreviewTask,
    SummaryTask,
    TaskStateEnum,
    TranscriptionTask,
)

JOB_KINDS: tuple[tuple[str, type[JobTask]], ...] = (
    ("OCR", OCRTask),
    ("Summaries", SummaryTask),
    ("Transcriptions", TranscriptionTask),
    ("Section trees", DocumentTreeTask),
    ("Previews", PreviewTask),
)
WAITING_STATES = (TaskStateEnum.PENDING, TaskStateEnum.IN_PROGRESS)
THOUSAND = 1_000
MAX_FEATURES = 3
MAX_DAILY_TEXT_CHARS = 300
DAILY_TEXT_KIND_KEY = "home_daily_text_kind"
DAILY_TEXT_LANGUAGE_KEY = "home_daily_text_language"
DAILY_TEXT_KINDS: tuple[str, ...] = get_args(DailyTextKind)
DAILY_TEXT_LANGUAGES: tuple[str, ...] = get_args(DailyTextLanguage)
DEFAULT_DAILY_TEXT_KIND = "quote"
DEFAULT_DAILY_TEXT_LANGUAGE = "en"

UsageReader = Callable[[str], tuple[int, int, int]]

logger = logging.getLogger(__name__)


def job_counts(yesterday: datetime, today: datetime) -> list[tuple[str, int, int]]:
    """
    Count waiting jobs and jobs failed yesterday, per job kind

    Args:
        yesterday (datetime): start of yesterday (naive UTC)
        today (datetime): start of today (naive UTC)
    Returns:
        list[tuple[str, int, int]]: kind label, waiting, failed yesterday
    """
    counts: list[tuple[str, int, int]] = []
    with get_db() as db:
        for label, model in JOB_KINDS:
            waiting = db.query(model).filter(model.state.in_(WAITING_STATES)).count()
            failed = (
                db.query(model)
                .filter(model.state == TaskStateEnum.FAILED)
                .filter(model.completed >= yesterday, model.completed < today)
                .count()
            )
            counts.append((label, waiting, failed))
    return counts


def jobs_section(context: DigestContext) -> str:
    """
    Part telling how many background jobs wait and how many failed yesterday

    Args:
        context (DigestContext): digest context
    Returns:
        str: section text
    """
    start = context.window.start
    counts = job_counts(start - ONE_DAY, start)
    waiting = sum(count for _, count, _ in counts)
    failed = sum(count for _, _, count in counts)
    if not waiting and not failed:
        return "⚙️ Jobs — queues empty, nothing failed yesterday"
    lines = [f"⚙️ Jobs — {waiting} waiting · {failed} failed yesterday"]
    busy = [
        f"{label} {count}" + (f" ({fails} failed)" if fails else "")
        for label, count, fails in counts
        if count or fails
    ]
    lines.append(f"{INDENT}{' · '.join(busy)}")
    return "\n".join(lines)


def tokens_text(tokens: int) -> str:
    """
    Format a token count compactly

    Args:
        tokens (int): tokens
    Returns:
        str: "950", "12.3k"
    """
    return str(tokens) if tokens < THOUSAND else f"{tokens / THOUSAND:.1f}k"


def ai_usage_section(context: DigestContext) -> str:
    """
    Part summing yesterday's AI requests and tokens, with the busiest features

    Args:
        context (DigestContext): digest context
    Returns:
        str: section text
    """
    start = context.window.start
    tokens = func.sum(AiUsage.input_tokens + AiUsage.output_tokens)
    with get_db() as db:
        base = db.query(AiUsage).filter(
            AiUsage.created >= start - ONE_DAY, AiUsage.created < start
        )
        requests = base.count()
        sent, received = base.with_entities(
            func.sum(AiUsage.input_tokens), func.sum(AiUsage.output_tokens)
        ).one()
        features = (
            base.with_entities(AiUsage.feature, tokens)
            .group_by(AiUsage.feature)
            .order_by(tokens.desc())
            .limit(MAX_FEATURES)
            .all()
        )
    if not requests:
        return "🤖 AI — no request yesterday"
    head = (
        f"🤖 AI — {requests} request(s) yesterday · "
        f"{tokens_text(int(sent or 0))} in / {tokens_text(int(received or 0))} out tokens"
    )
    top = " · ".join(
        f"{name} {tokens_text(int(total or 0))}" for name, total in features
    )
    return f"{head}\n{INDENT}By feature: {top}"


def disk_line(usage: UsageReader = shutil.disk_usage) -> str:
    """
    Describe how full the files storage is

    Args:
        usage (UsageReader): disk usage reader (total, used, free bytes)
    Returns:
        str: bullet line
    """
    try:
        total, used, _ = usage(str(FILES_ROOT))
    except OSError as error:
        return f"{BULLET}Disk: unreadable ({error.strerror or error})"
    percent = round(used * PERCENT / total) if total else 0
    return f"{BULLET}Disk: {percent}% used"


def update_line() -> str:
    """
    Describe whether a newer version is on GitHub (cached check)

    Args:
        None
    Returns:
        str: bullet line
    """
    from controllers.update_check import UPDATE_CHECKER

    status = UPDATE_CHECKER.status()
    if status.state == BEHIND_STATE:
        return f"{BULLET}Update: {status.behind_by} new change(s) available"
    return f"{BULLET}Update: {status.state.replace('_', ' ')}"


def system_section(context: DigestContext) -> str:
    """
    Part with the disk usage and the update status

    Args:
        context (DigestContext): digest context (unused: live state)
    Returns:
        str: section text
    """
    return f"🖥 System\n{disk_line()}\n{update_line()}"


def _choice(value: object, allowed: tuple[str, ...], fallback: str) -> str:
    """
    Read a setting limited to some values

    Args:
        value (object): stored value
        allowed (tuple[str, ...]): accepted values
        fallback (str): value otherwise
    Returns:
        str: value
    """
    return value if isinstance(value, str) and value in allowed else fallback


def daily_text_section(context: DigestContext) -> str:
    """
    Part with the text of the day (kind and language of Settings → Home)

    Args:
        context (DigestContext): digest context
    Returns:
        str: section text, empty when no provider answered
    """
    from views.daily_text import cache, provider_keys

    kind = _choice(
        context.read(DAILY_TEXT_KIND_KEY), DAILY_TEXT_KINDS, DEFAULT_DAILY_TEXT_KIND
    )
    language = _choice(
        context.read(DAILY_TEXT_LANGUAGE_KEY),
        DAILY_TEXT_LANGUAGES,
        DEFAULT_DAILY_TEXT_LANGUAGE,
    )
    try:
        text = cache.get(
            cast(DailyTextKind, kind),
            cast(DailyTextLanguage, language),
            context.window.day,
            provider_keys(),
        )
    except DailyTextError as error:
        logger.warning("Text of the day unavailable for the digest: %s", error)
        return ""
    author = f" — {text.author}" if text.author else ""
    return f"💬 {shorten(text.text, MAX_DAILY_TEXT_CHARS)}{author}"
