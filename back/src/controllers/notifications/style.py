"""Look of each event kind on every channel: emoji, ntfy tag, accent color, label."""

from dataclasses import dataclass

from controllers.notifications import events as ev

BLUE = 0x3B82F6
PURPLE = 0x8B5CF6
ORANGE = 0xF59E0B
RED = 0xEF4444
GREEN = 0x22C55E
TEAL = 0x14B8A6
YELLOW = 0xEAB308
GRAY = 0x64748B

FAILURE_SUFFIXES = ("_failed", ".failed")
APP_NAME = "AthenaCognis"


@dataclass(frozen=True)
class EventStyle:
    """Visual identity of one event kind."""

    emoji: str
    # ntfy turns a known emoji shortcode tag into the emoji itself.
    ntfy_tag: str
    color: int

    @property
    def hex_color(self) -> str:
        """
        Accent color as `#rrggbb`

        Args:
            None
        Returns:
            str: CSS hex color
        """
        return f"#{self.color:06x}"


FAILURE = EventStyle("⚠️", "warning", RED)
DEFAULT = EventStyle("🔔", "bell", GRAY)

STYLE_BY_KEY: dict[str, EventStyle] = {
    ev.MAIL_RECEIVED: EventStyle("📧", "envelope", BLUE),
    ev.MAIL_RULE_MATCHED: EventStyle("🏷️", "label", BLUE),
    ev.CALENDAR_EVENT_SOON: EventStyle("📅", "calendar", PURPLE),
    ev.TASK_DUE_SOON: EventStyle("⏰", "alarm_clock", ORANGE),
    ev.TASK_DUE: EventStyle("📌", "pushpin", RED),
    ev.ACTIVITY_GENERATED: EventStyle("📊", "bar_chart", TEAL),
    ev.JOB_COMPLETED: EventStyle("✅", "white_check_mark", GREEN),
    ev.UPDATE_AVAILABLE: EventStyle("🚀", "rocket", BLUE),
    ev.DISK_LOW: EventStyle("💾", "floppy_disk", RED),
    ev.DAILY_DIGEST: EventStyle("☀️", "sunny", YELLOW),
    ev.TEST_EVENT: DEFAULT,
}


def style_of(event_key: str) -> EventStyle:
    """
    Pick the style of an event kind (any failure looks the same)

    Args:
        event_key (str): event kind
    Returns:
        EventStyle: style, the bell one for unknown kinds
    """
    known = STYLE_BY_KEY.get(event_key)
    if known is not None:
        return known
    return FAILURE if event_key.endswith(FAILURE_SUFFIXES) else DEFAULT


def label_of(event_key: str) -> str:
    """
    Human name of an event kind, for footers

    Args:
        event_key (str): event kind
    Returns:
        str: built-in label, the key itself otherwise
    """
    known = ev.BUILTIN_BY_KEY.get(event_key)
    return known.label if known is not None else event_key


def footer_of(event_key: str) -> str:
    """
    Footer line naming the app and the event kind

    Args:
        event_key (str): event kind
    Returns:
        str: `AthenaCognis · <label>`
    """
    return f"{APP_NAME} · {label_of(event_key)}"
