"""App page a notification opens on tap, picked from its event kind and fields."""

from urllib.parse import urlencode

from controllers.notifications import events as ev
from controllers.notifications.events import Event

# Hidden event fields (not offered as template placeholders) that carry the target id.
MESSAGE_ID_FIELD = "message_id"
TASK_ID_FIELD = "task_id"
HOME_PATH = "/home"
MAIL_PATH = "/mail"
WORK_PATH = "/work"

# Page of each event kind; the id field, when present, opens the exact item.
PAGES: dict[str, tuple[str, str]] = {
    ev.MAIL_RECEIVED: (MAIL_PATH, MESSAGE_ID_FIELD),
    ev.MAIL_RULE_MATCHED: (MAIL_PATH, MESSAGE_ID_FIELD),
    ev.MAIL_SEND_FAILED: (MAIL_PATH, ""),
    ev.MAIL_SYNC_FAILED: (MAIL_PATH, ""),
    ev.CALENDAR_EVENT_SOON: ("/activity", ""),
    ev.TASK_DUE_SOON: (WORK_PATH, TASK_ID_FIELD),
    ev.TASK_DUE: (WORK_PATH, TASK_ID_FIELD),
    ev.ACTIVITY_GENERATED: ("/activity", ""),
    ev.ACTIVITY_FAILED: ("/activity", ""),
    ev.JOB_COMPLETED: ("/jobs", ""),
    ev.JOB_FAILED: ("/jobs", ""),
    ev.UPDATE_AVAILABLE: ("/settings", ""),
    ev.DISK_LOW: ("/settings", ""),
    ev.DAILY_DIGEST: (HOME_PATH, ""),
}
# Query parameter each page reads to open one item (mail.page `open`, work.page `task`).
ITEM_PARAMS: dict[str, str] = {MESSAGE_ID_FIELD: "open", TASK_ID_FIELD: "task"}


def link_of(event: Event) -> str:
    """
    Build the app path a notification of this event opens

    Args:
        event (Event): event
    Returns:
        str: path, with the item query parameter when the event names one
    """
    path, id_field = PAGES.get(event.key, (HOME_PATH, ""))
    item_id = event.fields.get(id_field, "") if id_field else ""
    if not item_id:
        return path
    return f"{path}?{urlencode({ITEM_PARAMS[id_field]: item_id})}"
