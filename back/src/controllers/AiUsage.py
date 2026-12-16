"""Token usage of the AI providers: record each request, report totals over a period."""

import logging
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from sqlalchemy import func
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from db import get_db
from db.models import AiUsage, utc_now
from tools.model_pricing import (
    GRID_CO2_GRAMS_PER_WH,
    WATER_ML_PER_WH,
    price_of,
    request_cost,
    request_energy_wh,
)
from tools.token_count import count_tokens
from tools.token_usage import UsageMeter

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class UsageEntry:
    """Tokens one AI request used."""

    provider: str
    model: str
    feature: str
    input_tokens: int
    output_tokens: int
    estimated: bool


@dataclass(frozen=True)
class UsageTotals:
    """Token totals of a group of requests."""

    input_tokens: int = 0
    output_tokens: int = 0
    calls: int = 0
    estimated_calls: int = 0


@dataclass(frozen=True)
class UsageEstimate:
    """Estimated cost and impact of a group of requests."""

    cost_usd: float = 0.0
    # Tokens of requests whose model has no known price (left out of cost_usd)
    unpriced_tokens: int = 0
    energy_wh: float = 0.0
    co2_grams: float = 0.0
    water_ml: float = 0.0


@dataclass(frozen=True)
class ModelUsage:
    """Token totals of one provider model."""

    provider: str
    model: str
    totals: UsageTotals
    estimate: UsageEstimate = field(default_factory=UsageEstimate)


@dataclass(frozen=True)
class FeatureUsage:
    """Token totals of one feature."""

    feature: str
    totals: UsageTotals
    estimate: UsageEstimate = field(default_factory=UsageEstimate)


@dataclass(frozen=True)
class ModelFeatureUsage:
    """Token totals of one provider model on one feature."""

    provider: str
    model: str
    feature: str
    totals: UsageTotals
    estimate: UsageEstimate = field(default_factory=UsageEstimate)


@dataclass(frozen=True)
class DayUsage:
    """Token totals of one provider model on one local day."""

    day: date
    provider: str
    model: str
    totals: UsageTotals
    estimate: UsageEstimate = field(default_factory=UsageEstimate)


@dataclass(frozen=True)
class UsageReport:
    """Token usage over a period."""

    totals: UsageTotals
    estimate: UsageEstimate = field(default_factory=UsageEstimate)
    by_model: list[ModelUsage] = field(default_factory=list)
    by_feature: list[FeatureUsage] = field(default_factory=list)
    by_model_feature: list[ModelFeatureUsage] = field(default_factory=list)
    by_day: list[DayUsage] = field(default_factory=list)


def measured_entry(
    identity: tuple[str, str, str], meter: UsageMeter, input_estimate: int, output: str
) -> UsageEntry:
    """
    Build the usage entry of a request, estimating the counts the provider did not report

    Args:
        identity (tuple[str, str, str]): provider, model, feature
        meter (UsageMeter): counts the provider reported
        input_estimate (int): local estimate of the input tokens
        output (str): answer text
    Returns:
        UsageEntry: entry
    """
    provider, model, feature = identity
    input_tokens = input_estimate if meter.input_tokens is None else meter.input_tokens
    output_tokens = count_tokens(output) if meter.output_tokens is None else meter.output_tokens
    return UsageEntry(
        provider=provider,
        model=model,
        feature=feature,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        estimated=meter.input_tokens is None or meter.output_tokens is None,
    )


def record_usage(entry: UsageEntry) -> None:
    """
    Store the usage of one request (a database failure is logged, never raised)

    Args:
        entry (UsageEntry): usage
    Returns:
        None
    """
    db = get_db()
    try:
        db.add(
            AiUsage(
                created=utc_now(),
                provider=entry.provider,
                model=entry.model,
                feature=entry.feature,
                input_tokens=entry.input_tokens,
                output_tokens=entry.output_tokens,
                estimated=entry.estimated,
            )
        )
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        logger.exception("AI usage not recorded for %s %s", entry.provider, entry.model)
    finally:
        db.close()


def totals_of(rows: Iterable[AiUsage]) -> UsageTotals:
    """
    Add up the counts of usage rows

    Args:
        rows (Iterable[AiUsage]): rows
    Returns:
        UsageTotals: totals
    """
    rows = list(rows)
    return UsageTotals(
        input_tokens=sum(row.input_tokens for row in rows),
        output_tokens=sum(row.output_tokens for row in rows),
        calls=len(rows),
        estimated_calls=sum(1 for row in rows if row.estimated),
    )


def estimate_of(rows: Iterable[AiUsage]) -> UsageEstimate:
    """
    Estimate the cost and impact of usage rows

    Args:
        rows (Iterable[AiUsage]): rows
    Returns:
        UsageEstimate: estimate
    """
    cost = 0.0
    unpriced = 0
    energy = 0.0
    for row in rows:
        energy += request_energy_wh(row.model, row.input_tokens, row.output_tokens)
        price = price_of(row.provider, row.model)
        if price is None:
            unpriced += row.input_tokens + row.output_tokens
            continue
        cost += request_cost(price, row.input_tokens, row.output_tokens)
    return UsageEstimate(
        cost_usd=cost,
        unpriced_tokens=unpriced,
        energy_wh=energy,
        co2_grams=energy * GRID_CO2_GRAMS_PER_WH,
        water_ml=energy * WATER_ML_PER_WH,
    )


def by_total_tokens(totals: UsageTotals) -> int:
    """
    Sort key: most tokens first

    Args:
        totals (UsageTotals): totals
    Returns:
        int: negated token total
    """
    return -(totals.input_tokens + totals.output_tokens)


def group_by_model(rows: list[AiUsage]) -> list[ModelUsage]:
    """
    Total the rows per provider model, most tokens first

    Args:
        rows (list[AiUsage]): rows
    Returns:
        list[ModelUsage]: totals per model
    """
    groups: dict[tuple[str, str], list[AiUsage]] = defaultdict(list)
    for row in rows:
        groups[(row.provider, row.model)].append(row)
    usages = [ModelUsage(provider, model, totals_of(group), estimate_of(group)) for (provider, model), group in groups.items()]
    return sorted(usages, key=lambda usage: by_total_tokens(usage.totals))


def group_by_feature(rows: list[AiUsage]) -> list[FeatureUsage]:
    """
    Total the rows per feature, most tokens first

    Args:
        rows (list[AiUsage]): rows
    Returns:
        list[FeatureUsage]: totals per feature
    """
    groups: dict[str, list[AiUsage]] = defaultdict(list)
    for row in rows:
        groups[row.feature].append(row)
    usages = [FeatureUsage(feature, totals_of(group), estimate_of(group)) for feature, group in groups.items()]
    return sorted(usages, key=lambda usage: by_total_tokens(usage.totals))


def group_by_model_feature(rows: list[AiUsage]) -> list[ModelFeatureUsage]:
    """
    Total the rows per provider model and feature, most tokens first

    Args:
        rows (list[AiUsage]): rows
    Returns:
        list[ModelFeatureUsage]: totals per model and feature
    """
    groups: dict[tuple[str, str, str], list[AiUsage]] = defaultdict(list)
    for row in rows:
        groups[(row.provider, row.model, row.feature)].append(row)
    usages = [
        ModelFeatureUsage(provider, model, feature, totals_of(group), estimate_of(group))
        for (provider, model, feature), group in groups.items()
    ]
    return sorted(usages, key=lambda usage: by_total_tokens(usage.totals))


def group_by_day(rows: list[AiUsage], utc_offset: timedelta) -> list[DayUsage]:
    """
    Total the rows per local day and provider model, oldest day first

    Args:
        rows (list[AiUsage]): rows
        utc_offset (timedelta): local time minus UTC
    Returns:
        list[DayUsage]: totals per day and provider model
    """
    groups: dict[tuple[date, str, str], list[AiUsage]] = defaultdict(list)
    for row in rows:
        groups[((row.created + utc_offset).date(), row.provider, row.model)].append(row)
    return [
        DayUsage(
            day,
            provider,
            model,
            totals_of(groups[(day, provider, model)]),
            estimate_of(groups[(day, provider, model)]),
        )
        for day, provider, model in sorted(groups)
    ]


def usage_report(db: Session, first_day: date, last_day: date, utc_offset: timedelta) -> UsageReport:
    """
    Report the token usage between two local days (both included)

    Args:
        db (Session): database session
        first_day (date): first local day
        last_day (date): last local day
        utc_offset (timedelta): local time minus UTC
    Returns:
        UsageReport: report
    Raises:
        ValueError: when the last day is before the first one
    """
    if last_day < first_day:
        raise ValueError("The last day is before the first day.")
    start = datetime.combine(first_day, datetime.min.time()) - utc_offset
    end = datetime.combine(last_day + timedelta(days=1), datetime.min.time()) - utc_offset
    rows = (
        db.query(AiUsage)
        .filter(AiUsage.created >= start, AiUsage.created < end)
        .order_by(AiUsage.created)
        .all()
    )
    return UsageReport(
        totals=totals_of(rows),
        estimate=estimate_of(rows),
        by_model=group_by_model(rows),
        by_feature=group_by_feature(rows),
        by_model_feature=group_by_model_feature(rows),
        by_day=group_by_day(rows, utc_offset),
    )


def first_usage_moment(db: Session) -> datetime | None:
    """
    Find when the first request was recorded

    Args:
        db (Session): database session
    Returns:
        datetime | None: naive UTC moment, None when nothing is recorded
    """
    earliest: datetime | None = db.query(func.min(AiUsage.created)).scalar()
    return earliest
