from collections.abc import Iterator
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from controllers import AiUsage
from controllers.AiUsage import (
    UsageEntry,
    UsageTotals,
    first_usage_moment,
    measured_entry,
    record_usage,
    usage_report,
)
from db.models import AiUsage as AiUsageRow
from db.models import Base
from tools.token_usage import UsageMeter

IDENTITY = ("Claude", "claude-sonnet", "chat")
PARIS = timedelta(hours=1)


@pytest.fixture
def db() -> Iterator[Session]:
    """
    Open a session on an empty in-memory SQLite database

    Returns:
        Iterator[Session]: session
    """
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()
    engine.dispose()


def add_row(db: Session, created: datetime, provider: str, feature: str, tokens: int) -> None:
    """
    Store one usage row (output = half the input)

    Args:
        db (Session): database session
        created (datetime): naive UTC moment
        provider (str): provider
        feature (str): feature
        tokens (int): input tokens
    Returns:
        None
    """
    db.add(
        AiUsageRow(
            created=created,
            provider=provider,
            model=f"{provider}-model",
            feature=feature,
            input_tokens=tokens,
            output_tokens=tokens // 2,
            estimated=provider == "llama",
        )
    )
    db.commit()


def test_reported_counts_are_kept() -> None:
    """
    Use the provider counts when both are reported

    Returns:
        None
    """
    entry = measured_entry(IDENTITY, UsageMeter(100, 20), 5, "answer")
    assert entry == UsageEntry("Claude", "claude-sonnet", "chat", 100, 20, False)


def test_missing_counts_are_estimated() -> None:
    """
    Fall back to the local estimates for counts the provider did not report

    Returns:
        None
    """
    entry = measured_entry(IDENTITY, UsageMeter(100, None), 5, "")
    assert entry == UsageEntry("Claude", "claude-sonnet", "chat", 100, 0, True)
    entry = measured_entry(IDENTITY, UsageMeter(), 5, "")
    assert entry.input_tokens == 5
    assert entry.estimated


def test_record_usage_stores_a_row(db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Write one row per recorded request

    Args:
        db (Session): database session
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    monkeypatch.setattr(AiUsage, "get_db", lambda: db)
    record_usage(UsageEntry("Gemini", "gemini-pro", "summary", 3, 4, False))
    row = db.query(AiUsageRow).one()
    assert (row.provider, row.model, row.feature) == ("Gemini", "gemini-pro", "summary")
    assert (row.input_tokens, row.output_tokens, row.estimated) == (3, 4, False)


def test_report_groups_by_model_feature_and_local_day(db: Session) -> None:
    """
    Keep rows of the local period and total them per model, feature and local day

    Args:
        db (Session): database session
    Returns:
        None
    """
    add_row(db, datetime(2026, 11, 30, 22, 59), "Claude", "chat", 1000)
    add_row(db, datetime(2026, 11, 30, 23, 30), "Claude", "chat", 100)
    add_row(db, datetime(2026, 12, 1, 10, 0), "llama", "summary", 10)
    add_row(db, datetime(2026, 12, 1, 23, 0), "Claude", "chat", 7)
    report = usage_report(db, date(2026, 12, 1), date(2026, 12, 1), PARIS)
    assert report.totals == UsageTotals(110, 55, 2, 1)
    assert [usage.provider for usage in report.by_model] == ["Claude", "llama"]
    assert [usage.feature for usage in report.by_feature] == ["chat", "summary"]
    assert [(usage.model, usage.feature) for usage in report.by_model_feature] == [
        ("Claude-model", "chat"),
        ("llama-model", "summary"),
    ]
    assert [(day.day, day.provider, day.model) for day in report.by_day] == [
        (date(2026, 12, 1), "Claude", "Claude-model"),
        (date(2026, 12, 1), "llama", "llama-model"),
    ]
    assert report.estimate.unpriced_tokens == 150
    assert report.estimate.cost_usd == 0.0
    assert report.estimate.energy_wh > 0


def test_report_rejects_reversed_period(db: Session) -> None:
    """
    Refuse a last day before the first day

    Args:
        db (Session): database session
    Returns:
        None
    """
    with pytest.raises(ValueError):
        usage_report(db, date(2026, 12, 2), date(2026, 12, 1), PARIS)


def test_first_usage_moment(db: Session) -> None:
    """
    Give the earliest recorded moment, None when empty

    Args:
        db (Session): database session
    Returns:
        None
    """
    assert first_usage_moment(db) is None
    add_row(db, datetime(2026, 12, 1, 10, 0), "Claude", "chat", 1)
    add_row(db, datetime(2026, 11, 1, 10, 0), "Claude", "chat", 1)
    assert first_usage_moment(db) == datetime(2026, 11, 1, 10, 0)


def test_route_reports_and_rejects_reversed_period(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Serve the report as JSON and answer 400 for a reversed period

    Args:
        db (Session): database session
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from views import ai_usage

    monkeypatch.setattr(ai_usage, "get_db", lambda: db)
    add_row(db, datetime(2026, 12, 1, 10, 0), "Claude", "chat", 10)
    app = FastAPI()
    app.include_router(ai_usage.router)
    client = TestClient(app)
    params = {"first_day": "2026-12-01", "last_day": "2026-12-01", "utc_offset_minutes": 60}
    body = client.get("/ai/usage", params=params).json()
    assert body["tracking_since"] == "2026-12-01T10:00:00"
    assert body["report"]["totals"]["input_tokens"] == 10
    assert body["report"]["by_day"][0]["day"] == "2026-12-01"
    params["first_day"] = "2026-12-02"
    assert client.get("/ai/usage", params=params).status_code == 400
