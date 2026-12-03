"""Out-of-the-box notification setup: useful events routed to the in-app bell.

Noisy events (every finished job, every rule hit) get no route: the user adds one.
"""

from controllers.notifications import events as ev
from controllers.notifications.config import APP_ENDPOINT_KIND

APP_ENDPOINT_ID = "app"
TASK_LEAD_KEY = "notification_task_lead_minutes"
CALENDAR_LEAD_KEY = "notification_calendar_lead_minutes"
DIGEST_TIME_KEY = "notification_digest_time"
DISK_THRESHOLD_KEY = "notification_disk_threshold_percent"

DEFAULT_TASK_LEAD_MINUTES = 60
DEFAULT_CALENDAR_LEAD_MINUTES = 15
DEFAULT_DIGEST_TIME = "08:00"
DEFAULT_DISK_THRESHOLD_PERCENT = 90

Json = dict[str, object]


def _route(
    route_id: str,
    name: str,
    events: list[str],
    priority: str,
    conditions: list[Json] | None = None,
) -> Json:
    """
    Stored form of a route to the in-app bell, with the event default texts

    Args:
        route_id (str): identifier
        name (str): name
        events (list[str]): event keys or groups
        priority (str): low, normal or high
        conditions (list[Json] | None): conditions, None for none
    Returns:
        Json: route
    """
    return {
        "id": route_id,
        "name": name,
        "enabled": True,
        "events": events,
        "conditions": conditions or [],
        "match": "all",
        "endpoints": [APP_ENDPOINT_ID],
        "priority": priority,
        "title": "",
        "message": "",
    }


DEFAULT_ENDPOINTS: list[Json] = [
    {
        "id": APP_ENDPOINT_ID,
        "name": "In-app",
        "kind": APP_ENDPOINT_KIND,
        "enabled": True,
        "options": {},
    }
]

DEFAULT_ROUTES: list[Json] = [
    _route(
        "priority-mail",
        "Priority mail",
        [ev.MAIL_RECEIVED],
        "high",
        [{"field": "priority", "operator": "equals", "value": "high"}],
    ),
    _route(
        "mail-problems",
        "Mail problems",
        [ev.MAIL_SEND_FAILED, ev.MAIL_SYNC_FAILED],
        "high",
    ),
    _route("meetings", "Meeting reminders", [ev.CALENDAR_EVENT_SOON], "high"),
    _route("tasks", "Task deadlines", [ev.TASK_DUE_SOON, ev.TASK_DUE], "normal"),
    _route(
        "activity",
        "Activity reports",
        [ev.ACTIVITY_GENERATED, ev.ACTIVITY_FAILED],
        "low",
    ),
    _route("failed-jobs", "Failed jobs", [ev.JOB_FAILED], "normal"),
    _route("daily-digest", "Morning digest", [ev.DAILY_DIGEST], "normal"),
    _route("system", "System", [ev.UPDATE_AVAILABLE, ev.DISK_LOW], "normal"),
]

DEFAULT_SETTINGS: Json = {
    TASK_LEAD_KEY: DEFAULT_TASK_LEAD_MINUTES,
    CALENDAR_LEAD_KEY: DEFAULT_CALENDAR_LEAD_MINUTES,
    DIGEST_TIME_KEY: DEFAULT_DIGEST_TIME,
    DISK_THRESHOLD_KEY: DEFAULT_DISK_THRESHOLD_PERCENT,
}
