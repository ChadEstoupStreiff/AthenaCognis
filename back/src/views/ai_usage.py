"""AI usage route: tokens the AI providers used over a period."""

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy.exc import SQLAlchemyError

from controllers.AiUsage import UsageReport, first_usage_moment, usage_report
from db import get_db

router = APIRouter(prefix="/ai", tags=["AI"])

logger = logging.getLogger(__name__)

# Bounds of a real UTC offset (UTC-14:00 to UTC+14:00), in minutes
MAX_UTC_OFFSET_MINUTES = 14 * 60


@dataclass(frozen=True)
class AiUsageResponse:
    """Token usage over a period, and when recording began (naive UTC, None if never)."""

    tracking_since: datetime | None
    report: UsageReport


@router.get("/usage")
def ai_usage(
    first_day: date,
    last_day: date,
    utc_offset_minutes: int = Query(
        0, ge=-MAX_UTC_OFFSET_MINUTES, le=MAX_UTC_OFFSET_MINUTES
    ),
) -> AiUsageResponse:
    """
    Return the tokens used between two local days (both included)

    Args:
        first_day (date): first local day
        last_day (date): last local day
        utc_offset_minutes (int): local time minus UTC, in minutes
    Returns:
        AiUsageResponse: usage
    Raises:
        HTTPException: 400 for a reversed period, 500 when the database cannot be read
    """
    db = get_db()
    try:
        offset = timedelta(minutes=utc_offset_minutes)
        report = usage_report(db, first_day, last_day, offset)
        return AiUsageResponse(tracking_since=first_usage_moment(db), report=report)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except SQLAlchemyError as error:
        logger.exception("AI usage report failed")
        raise HTTPException(status_code=500, detail="AI usage unavailable") from error
    finally:
        db.close()
