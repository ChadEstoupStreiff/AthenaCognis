"""Catalog of notification events: built-in ones."""

from dataclasses import dataclass, field

TEST_EVENT = "notification.test"

MAIL_RECEIVED = "mail.received"
MAIL_RULE_MATCHED = "mail.rule_matched"
MAIL_SEND_FAILED = "mail.send_failed"
MAIL_SYNC_FAILED = "mail.sync_failed"
CALENDAR_EVENT_SOON = "calendar.event_soon"
TASK_DUE_SOON = "task.due_soon"
TASK_DUE = "task.due"
ACTIVITY_GENERATED = "activity.generated"
ACTIVITY_FAILED = "activity.failed"
JOB_COMPLETED = "job.completed"
JOB_FAILED = "job.failed"
UPDATE_AVAILABLE = "update.available"
DISK_LOW = "system.disk_low"
DAILY_DIGEST = "digest.daily"


@dataclass(frozen=True)
class Event:
    """One occurrence of an event, with its fields as text."""

    key: str
    fields: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class EventType:
    """One kind of event a route can listen to."""

    key: str
    label: str
    description: str
    # Fields carried by the event, usable in conditions and `{field}` templates.
    fields: tuple[str, ...]
    default_title: str
    default_message: str

    def view(self) -> dict[str, object]:
        """
        Serialize for the settings page

        Args:
            None
        Returns:
            dict[str, object]: event description
        """
        return {
            "key": self.key,
            "label": self.label,
            "description": self.description,
            "fields": list(self.fields),
            "default_title": self.default_title,
            "default_message": self.default_message,
        }


BUILTIN_EVENTS: tuple[EventType, ...] = (
    EventType(
        MAIL_RECEIVED,
        "Mail received",
        "A new message arrived in an inbox. `priority` is high for VIP senders "
        "(the Priority box).",
        (
            "account",
            "sender",
            "sender_name",
            "subject",
            "snippet",
            "category",
            "priority",
        ),
        "Mail from {sender_name}",
        "{subject}\n{snippet}",
    ),
    EventType(
        MAIL_RULE_MATCHED,
        "Mail rule matched",
        "A mail rule acted on a received message.",
        ("account", "rule", "sender", "subject", "actions"),
        "Rule “{rule}” matched",
        "{subject}\n✉️ {sender}\n⚙️ {actions}",
    ),
    EventType(
        MAIL_SEND_FAILED,
        "Mail not sent",
        "A message of the Outbox could not be sent.",
        ("account", "to", "subject", "error"),
        "Mail not sent: {subject}",
        "✉️ To {to}\n{error}",
    ),
    EventType(
        MAIL_SYNC_FAILED,
        "Mail sync failed",
        "The background fetch of a mail account failed.",
        ("account", "error"),
        "Mail sync failed: {account}",
        "{error}",
    ),
    EventType(
        CALENDAR_EVENT_SOON,
        "Meeting soon",
        "An event of a linked agenda (Activity → Agenda) starts soon.",
        ("title", "start", "minutes", "location", "calendar"),
        "In {minutes} min: {title}",
        "🕒 {start}\n📍 {location}",
    ),
    EventType(
        TASK_DUE_SOON,
        "Task due soon",
        "An open task reaches its end date soon.",
        ("title", "description", "due", "minutes", "priority"),
        "Due in {minutes} min: {title}",
        "🕒 Due {due}\n{description}",
    ),
    EventType(
        TASK_DUE,
        "Task due",
        "An open task reached its end date.",
        ("title", "description", "due", "priority"),
        "Task due: {title}",
        "🕒 Due {due}\n{description}",
    ),
    EventType(
        ACTIVITY_GENERATED,
        "Activity report ready",
        "An activity summary or time entries were generated.",
        ("period", "result"),
        "Activity report ready",
        "🗓️ {period}\n{result}",
    ),
    EventType(
        ACTIVITY_FAILED,
        "Activity generation failed",
        "An activity summary could not be generated.",
        ("period", "error"),
        "Activity generation failed",
        "🗓️ {period}\n{error}",
    ),
    EventType(
        JOB_COMPLETED,
        "Job finished",
        "A background job (OCR, summary, transcription, preview...) finished.",
        ("job", "file", "result"),
        "{job} finished",
        "📄 {file}",
    ),
    EventType(
        JOB_FAILED,
        "Job failed",
        "A background job (OCR, summary, transcription, preview...) failed.",
        ("job", "file", "error"),
        "{job} failed",
        "📄 {file}\n{error}",
    ),
    EventType(
        UPDATE_AVAILABLE,
        "Update available",
        "A new AthenaCognis version is on GitHub.",
        ("behind_by", "branch"),
        "AthenaCognis update available",
        "{behind_by} new change(s) on {branch}.\nRun the start launcher to update.",
    ),
    EventType(
        DISK_LOW,
        "Disk almost full",
        "The storage holding your files passed the alert threshold.",
        ("used_percent", "free_gb"),
        "Disk {used_percent}% full",
        "{free_gb} GB left for files, OCR, models and the database.",
    ),
    EventType(
        DAILY_DIGEST,
        "Morning digest",
        "Once a day at the digest time (or from Settings → Notifications): the parts"
        " picked in the settings (mail, agenda, tasks, boards, activity, system…),"
        " optionally rewritten by the AI.",
        (
            "date",
            "unread_mails",
            "priority_mails",
            "other_mails",
            "flagged_mails",
            "needs_reply",
            "new_mails",
            "events_today",
            "tasks_today",
            "tasks_overdue",
            "tasks_tomorrow",
            "tasks_week",
            "tasks_done_yesterday",
            "cards_moved_yesterday",
            "hours_yesterday",
            "mail_section",
            "mail_reply_section",
            "outbox_section",
            "agenda_section",
            "tasks_section",
            "week_section",
            "boards_section",
            "projects_section",
            "notes_section",
            "activity_section",
            "activity_summary_section",
            "activity_status_section",
            "activity_journal_section",
            "activity_sources_section",
            "jobs_section",
            "ai_usage_section",
            "system_section",
            "daily_text_section",
            "summary",
            "plain_summary",
        ),
        "Your day: {date}",
        "{summary}",
    ),
    EventType(
        TEST_EVENT,
        "Test",
        "Sent by the Test button of an endpoint.",
        ("message",),
        "AthenaCognis test",
        "{message}",
    ),
)

BUILTIN_BY_KEY: dict[str, EventType] = {event.key: event for event in BUILTIN_EVENTS}
