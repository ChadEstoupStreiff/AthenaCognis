from datetime import datetime, timedelta

from controllers.activity.manual_entries import ManualEntry
from controllers.activity.manual_markdown import (
    TimeSpan,
    clean_heading,
    format_minutes,
    parse_entry,
)
from controllers.activity.manual_source import entry_activities

NOON_UTC = datetime(2026, 11, 18, 11)
DAY = "2026-11-18"
JOURNAL = """Slow morning, mostly reading.

## 09:30–11:00 Client call ACME #sales @alice ~1h
- [x] Sent quote https://crm.example.org/q/42.
- [ ] Follow up Friday

## 14:00 Refactor mail rules #godassistant
```
## 15:00 not a heading #notatag
```
Mail bob@x.org about page#anchor and `#code`.
"""


def entry(content: str) -> ManualEntry:
    """
    Build a stored entry of DAY

    Args:
        content (str): Markdown
    Returns:
        ManualEntry: entry at local noon
    """
    return ManualEntry(DAY, NOON_UTC, content, NOON_UTC)


def test_timed_headings_split_the_day() -> None:
    leading, call, refactor = parse_entry(JOURNAL)
    assert leading.span is None and leading.body == "Slow morning, mostly reading."
    assert call.span == TimeSpan(9 * 60 + 30, 11 * 60)
    assert call.tags == ("sales",) and call.people == ("alice",)
    assert call.duration == 60
    assert call.tasks.done == ("Sent quote https://crm.example.org/q/42.",)
    assert call.tasks.open == ("Follow up Friday",)
    assert call.link == "https://crm.example.org/q/42"
    assert refactor.tags == ("godassistant",)
    assert refactor.people == () and refactor.link is None
    assert "## 15:00 not a heading" in refactor.body


def test_duration_comes_from_range_or_marks() -> None:
    [block] = parse_entry("## 23:30-00:15 Deploy")
    assert block.duration == 45
    [block] = parse_entry("## 8h00 Writing ~1h30 ~1.5h ~20min")
    assert block.span == TimeSpan(8 * 60)
    assert block.duration == 90 + 90 + 20
    assert format_minutes(200) == "3h20"
    assert format_minutes(120) == "2h"
    assert format_minutes(5) == "5m"


def test_invalid_times_are_plain_headings() -> None:
    [block] = parse_entry("## 25:00 Party\n## 10:75 Late")
    assert block.span is None
    assert "## 10:75 Late" in block.body


def test_clean_heading_drops_marks_only() -> None:
    assert clean_heading("Call ACME #sales @alice ~1h") == "Call ACME"


def test_blocks_become_activities_at_their_local_time() -> None:
    leading, call, refactor = entry_activities(entry(JOURNAL))
    assert leading.id == f"manual:{DAY}" and leading.kind == "journal"
    assert leading.occurred_at == NOON_UTC
    assert call.id == f"manual:{DAY}:1" and call.kind == "session"
    assert call.occurred_at == NOON_UTC - timedelta(hours=2, minutes=30)
    assert call.title == "Client call ACME"
    assert call.actors == ("alice",)
    assert call.link == "https://crm.example.org/q/42"
    assert call.details == {
        "day": DAY,
        "start": "09:30",
        "end": "11:00",
        "duration": "1h",
        "tags": "sales",
        "tasks_done": "Sent quote https://crm.example.org/q/42.",
        "tasks_open": "Follow up Friday",
    }
    assert refactor.id == f"manual:{DAY}:2"
    assert refactor.occurred_at == NOON_UTC + timedelta(hours=2)


def test_untimed_entry_stays_one_journal() -> None:
    [activity] = entry_activities(entry("# Shipped #release\n- [ ] write docs"))
    assert activity.id == f"manual:{DAY}"
    assert activity.title == "Shipped #release"
    assert activity.details == {
        "day": DAY,
        "tags": "release",
        "tasks_open": "write docs",
    }
