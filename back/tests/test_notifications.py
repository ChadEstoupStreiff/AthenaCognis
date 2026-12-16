from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import views.notifications
from controllers.notifications import defaults, dispatcher, due_tasks
from controllers.notifications.config import (
    ENABLED_KEY,
    ROUTES_KEY,
    Condition,
    Endpoint,
    parse_endpoints,
    parse_routes,
)
from controllers.notifications.dispatcher import (
    NotificationDispatcher,
    dispatch,
    make_event,
    record,
)
from controllers.notifications.events import Event
from controllers.notifications.routing import (
    Message,
    compose,
    holds,
    matches,
    render,
    render_lines,
)
from controllers.notifications.senders import (
    DISCORD_MAX_DESCRIPTION_CHARS,
    DeliveryError,
    HttpCall,
    build_call,
    deliver,
)
from controllers.notifications.style import style_of
from db.models import NotificationLog, Task
from conftest import SessionFactory

NTFY = {
    "id": "ntfy-1",
    "name": "Phone",
    "kind": "ntfy",
    "options": {"server": "https://ntfy.sh/", "topic": "athena", "token": ""},
}
DISCORD = {
    "id": "discord-1",
    "name": "Discord",
    "kind": "discord",
    "options": {"url": "https://discord.example/hook"},
}
BOSS_ROUTE = {
    "id": "route-1",
    "name": "Boss mail",
    "events": ["mail.received"],
    "conditions": [{"field": "sender", "operator": "contains", "value": "BOSS@"}],
    "endpoints": ["ntfy-1", "missing"],
    "priority": "high",
    "title": "Mail from {sender_name}",
    "message": "{subject}",
}
BOSS_MAIL = Event(
    "mail.received",
    {"sender": "boss@corp.example", "sender_name": "Boss", "subject": "Budget"},
)


def route_with(**changes: object) -> dict[str, object]:
    """
    Copy the boss route with some values changed

    Args:
        **changes (object): values replaced
    Returns:
        dict[str, object]: stored route
    """
    return {**BOSS_ROUTE, **changes}


def test_parses_valid_endpoints_and_drops_the_others() -> None:
    """
    Keep endpoints of a known kind with every required option and http(s) URLs

    Returns:
        None
    """
    raw = [
        NTFY,
        {**NTFY, "kind": "pager"},
        {**NTFY, "options": {"server": "ftp://x", "topic": "t"}},
        {**DISCORD, "options": {}},
        {**DISCORD, "enabled": False},
        "text",
    ]
    endpoints = parse_endpoints(raw)
    assert [endpoint.id for endpoint in endpoints] == ["ntfy-1", "discord-1"]
    assert endpoints[1].enabled is False
    assert parse_endpoints(None) == []


def test_parses_routes_with_defaults_and_drops_bad_conditions() -> None:
    """
    Fill priority and match defaults, drop invalid conditions, require events and endpoints

    Returns:
        None
    """
    raw = [
        route_with(
            priority="urgent",
            match="none",
            conditions=[
                {"field": "sender", "operator": "regex", "value": "("},
                {"field": "subject", "operator": "equals", "value": "Hi"},
            ],
        ),
        route_with(id="no-events", events=[]),
        route_with(id="no-endpoints", endpoints=[]),
    ]
    routes = parse_routes(raw)
    assert len(routes) == 1
    assert routes[0].priority == "normal"
    assert routes[0].match == "all"
    assert routes[0].conditions == (Condition("subject", "equals", "Hi"),)


@pytest.mark.parametrize(
    ("operator", "value", "expected"),
    [
        ("contains", "BOSS", True),
        ("not_contains", "boss", False),
        ("equals", "boss@corp.example", True),
        ("not_equals", "boss@corp.example", False),
        ("starts_with", "boss@", True),
        ("regex", r"@corp\.example$", True),
        ("regex", r"^other", False),
    ],
)
def test_conditions_ignore_case(operator: str, value: str, expected: bool) -> None:
    """
    Check every operator on the sender field

    Args:
        operator (str): operator
        value (str): expected value
        expected (bool): outcome
    Returns:
        None
    """
    assert holds(Condition("sender", operator, value), BOSS_MAIL.fields) is expected


def test_route_matching_follows_events_groups_and_match_mode() -> None:
    """
    Match exact keys, `group.*`, `*` (never tests), and any/all conditions

    Returns:
        None
    """
    other_sender = Event("mail.received", {"sender": "someone@else.example"})
    route = parse_routes([BOSS_ROUTE])[0]
    assert matches(route, BOSS_MAIL)
    assert not matches(route, other_sender)
    group = parse_routes([route_with(events=["mail.*"], conditions=[])])[0]
    assert matches(group, Event("mail.send_failed"))
    assert not matches(group, Event("job.failed"))
    every = parse_routes([route_with(events=["*"], conditions=[])])[0]
    assert matches(every, Event("job.failed"))
    assert not matches(every, Event("notification.test"))
    either = route_with(
        match="any",
        conditions=[
            {"field": "sender", "operator": "contains", "value": "nobody"},
            {"field": "subject", "operator": "contains", "value": "budget"},
        ],
    )
    assert matches(parse_routes([either])[0], BOSS_MAIL)
    disabled = parse_routes([route_with(enabled=False)])[0]
    assert not matches(disabled, BOSS_MAIL)


def test_render_keeps_unknown_and_malformed_placeholders() -> None:
    """
    Fill known fields, leave unknown ones, send a malformed template as is

    Returns:
        None
    """
    assert (
        render("{subject} {missing} {event}", BOSS_MAIL)
        == "Budget {missing} mail.received"
    )
    assert render("{subject", BOSS_MAIL) == "{subject"


def test_compose_uses_event_defaults_when_route_text_is_empty() -> None:
    """
    Fall back to the event's default title and message

    Returns:
        None
    """
    route = parse_routes([route_with(title="", message="")])[0]
    message = compose(
        route, Event("job.failed", {"job": "OCR", "file": "a.pdf", "error": "x"})
    )
    assert message == Message("OCR failed", "📄 a.pdf\nx", "high")


def test_builds_calls_for_each_http_endpoint() -> None:
    """
    Shape ntfy, Discord, Telegram and webhook calls

    Returns:
        None
    """
    message = Message("Title", "Body", "high")
    ntfy = build_call(parse_endpoints([NTFY])[0], message, BOSS_MAIL)
    assert ntfy.url == "https://ntfy.sh"
    assert ntfy.json_body["topic"] == "athena"
    assert ntfy.json_body["priority"] == 5
    assert ntfy.json_body["tags"] == ["envelope"]
    assert "click" not in ntfy.json_body
    assert "Authorization" not in ntfy.headers
    discord = build_call(parse_endpoints([DISCORD])[0], message, BOSS_MAIL)
    embed = discord.json_body["embeds"][0]  # type: ignore[index]
    assert embed["title"] == "📧 Title"
    assert embed["description"] == "Body"
    assert embed["color"] == 0x3B82F6
    assert embed["footer"] == {"text": "AthenaCognis · Mail received"}
    telegram = Endpoint(
        "t", "T", "telegram", True, {"bot_token": "123:abc", "chat_id": "42"}
    )
    call = build_call(telegram, Message("T", "B", "low"), BOSS_MAIL)
    assert call.url == "https://api.telegram.org/bot123:abc/sendMessage"
    assert call.json_body["disable_notification"] is True
    assert call.json_body["parse_mode"] == "HTML"
    hook = Endpoint(
        "w", "W", "webhook", True, {"url": "https://x", "authorization": "Bearer k"}
    )
    webhook = build_call(hook, message, BOSS_MAIL)
    assert webhook.headers == {"Authorization": "Bearer k"}
    assert webhook.json_body["fields"] == BOSS_MAIL.fields


def test_compose_drops_lines_whose_fields_are_empty() -> None:
    """
    Skip a default line when its only field is empty, keep unknown placeholders

    Returns:
        None
    """
    route = parse_routes([route_with(title="", message="", events=["*"])])[0]
    meeting = Event(
        "calendar.event_soon",
        {"title": "Standup", "minutes": "15", "start": "09:00", "location": ""},
    )
    assert compose(route, meeting).body == "🕒 09:00"
    assert render_lines("{missing}\n{location}", meeting) == "{missing}"


def test_compose_falls_back_to_the_event_label_for_an_empty_title() -> None:
    """
    Use the event label when the title renders empty

    Returns:
        None
    """
    route = parse_routes([route_with(title="{sender_name}")])[0]
    message = compose(route, Event("mail.received", {"sender_name": ""}))
    assert message.title == "Mail received"


@pytest.mark.parametrize(
    ("event_key", "emoji", "tag"),
    [
        ("mail.received", "📧", "envelope"),
        ("mail.sync_failed", "⚠️", "warning"),
        ("job.failed", "⚠️", "warning"),
        ("custom.thing", "🔔", "bell"),
    ],
)
def test_style_of_events(event_key: str, emoji: str, tag: str) -> None:
    """
    Give each event kind its emoji and ntfy tag, failures share one look

    Args:
        event_key (str): event kind
        emoji (str): expected emoji
        tag (str): expected ntfy tag
    Returns:
        None
    """
    style = style_of(event_key)
    assert (style.emoji, style.ntfy_tag) == (emoji, tag)


def test_phone_endpoints_open_the_app_on_tap() -> None:
    """
    Add click URL and icon to ntfy, click extras to Gotify, when the URL is set

    Returns:
        None
    """
    message = Message("Title", "Body", "normal")
    ntfy = parse_endpoints(
        [{**NTFY, "options": {**NTFY["options"], "click": "https://athena.lan/"}}]  # type: ignore[dict-item]
    )[0]
    call = build_call(ntfy, message, BOSS_MAIL)
    assert call.json_body["click"] == "https://athena.lan"
    assert call.json_body["icon"] == "https://athena.lan/logo.png"
    gotify = Endpoint(
        "g",
        "G",
        "gotify",
        True,
        {"server": "https://g.lan", "token": "k", "click": "https://athena.lan"},
    )
    body = build_call(gotify, message, BOSS_MAIL).json_body
    assert body["title"] == "📧 Title"
    assert body["extras"] == {
        "client::notification": {"click": {"url": "https://athena.lan"}}
    }


def test_slack_call_escapes_markup_and_colors_the_attachment() -> None:
    """
    Escape Slack markup and color the attachment with the event accent

    Returns:
        None
    """
    slack = Endpoint("s", "S", "slack", True, {"url": "https://hooks.slack"})
    body = build_call(slack, Message("A<b>", "x & y", "normal"), BOSS_MAIL).json_body
    attachment = body["attachments"][0]  # type: ignore[index]
    assert attachment["color"] == "#3b82f6"
    assert attachment["blocks"][0]["text"]["text"] == "*📧 A&lt;b&gt;*\nx &amp; y"
    assert body["text"] == "📧 A<b>"


def test_email_endpoint_sends_mail_instead_of_http() -> None:
    """
    Deliver the email kind through the mail sender

    Returns:
        None
    """
    sent: list[tuple[str, str, str, str]] = []
    posted: list[HttpCall] = []
    endpoint = Endpoint(
        "e", "Mail", "email", True, {"account_id": "acc", "to": "me@x.org"}
    )

    def fake_mail(account_id: str, to: str, subject: str, body: str) -> None:
        """
        Record a mail

        Args:
            account_id (str): account
            to (str): recipient
            subject (str): subject
            body (str): body
        Returns:
            None
        """
        sent.append((account_id, to, subject, body))

    deliver(
        endpoint, Message("Hi", "Body", "normal"), BOSS_MAIL, posted.append, fake_mail
    )
    assert sent == [
        (
            "acc",
            "me@x.org",
            "[AthenaCognis] 📧 Hi",
            "Body\n\n-- \nAthenaCognis · Mail received",
        )
    ]
    assert posted == []


def test_dispatch_sends_to_enabled_endpoints_and_reports_failures() -> None:
    """
    Deliver through matching routes only, skip unknown endpoints, keep going after a failure

    Returns:
        None
    """
    endpoints = parse_endpoints([NTFY, DISCORD])
    routes = parse_routes(
        [
            route_with(endpoints=["ntfy-1", "missing", "discord-1"]),
            route_with(id="r2", name="Jobs", events=["job.failed"]),
        ]
    )
    calls: list[str] = []

    def flaky(endpoint: Endpoint, message: Message, event: Event) -> None:
        """
        Accept ntfy, refuse Discord

        Args:
            endpoint (Endpoint): endpoint
            message (Message): text
            event (Event): event
        Returns:
            None
        Raises:
            DeliveryError: for Discord
        """
        calls.append(endpoint.id)
        if endpoint.kind == "discord":
            raise DeliveryError("HTTP 404: unknown webhook")

    deliveries = dispatch(BOSS_MAIL, routes, endpoints, flaky)
    assert calls == ["ntfy-1", "discord-1"]
    assert [(d.endpoint, d.delivered, d.error) for d in deliveries] == [
        ("Phone", True, ""),
        ("Discord", False, "HTTP 404: unknown webhook"),
    ]
    assert deliveries[0].title == "Mail from Boss"


def test_emit_follows_master_switch_and_enabled_routes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Queue only events an enabled route hears while notifications are on, as text fields

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    import queue

    events: queue.Queue[Event] = queue.Queue()
    monkeypatch.setattr(NotificationDispatcher, "events", events)
    settings: dict[str, object] = {
        ENABLED_KEY: False,
        ROUTES_KEY: [
            route_with(id="due", events=["task.*"]),
            route_with(id="jobs", events=["job.failed"], enabled=False),
        ],
    }
    monkeypatch.setattr(NotificationDispatcher, "read_setting", settings.get)
    NotificationDispatcher.emit("task.due", {"file": "a"})
    assert events.empty()
    settings[ENABLED_KEY] = True
    NotificationDispatcher.emit("job.failed", {"file": "a"})
    assert events.empty()
    NotificationDispatcher.emit("task.due", {"priority": 2.0, "description": None})
    assert events.get_nowait() == Event(
        "task.due", {"priority": "2.0", "description": ""}
    )


@pytest.fixture
def notification_db(
    session_factory: SessionFactory, monkeypatch: pytest.MonkeyPatch
) -> SessionFactory:
    """
    Point the notification modules to the test database

    Args:
        session_factory (SessionFactory): test database
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        SessionFactory: session factory
    """
    for module in (dispatcher, due_tasks, views.notifications):
        monkeypatch.setattr(module, "get_db", session_factory)
    return session_factory


def test_record_keeps_the_latest_rows(
    notification_db: SessionFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Prune the log beyond its size limit

    Args:
        notification_db (SessionFactory): test database
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    monkeypatch.setattr(dispatcher, "MAX_LOG_ROWS", 3)
    deliveries = dispatch(
        BOSS_MAIL,
        parse_routes([BOSS_ROUTE]),
        parse_endpoints([NTFY]),
        lambda endpoint, message, event: None,
    )
    for _ in range(5):
        record(deliveries)
    with notification_db() as db:
        assert db.query(NotificationLog).count() == 3


def test_due_tasks_are_reported_once(notification_db: SessionFactory) -> None:
    """
    Emit open tasks whose end date falls in the checked window only

    Args:
        notification_db (SessionFactory): test database
    Returns:
        None
    """
    start = datetime(2026, 12, 3, 9, 0)
    with notification_db() as db:
        db.add_all(
            [
                Task(
                    title="Report", end_date=start + timedelta(minutes=1), priority=1.0
                ),
                Task(
                    title="Done",
                    end_date=start + timedelta(minutes=1),
                    completed=start,
                    priority=0.0,
                ),
                Task(title="Later", end_date=start + timedelta(hours=2), priority=0.0),
            ]
        )
        db.commit()
    sent: list[tuple[str, dict[str, object]]] = []
    window_end = start + timedelta(minutes=5)
    count = due_tasks.report_due(
        start, window_end, lambda key, fields: sent.append((key, fields))
    )
    assert count == 1
    assert sent[0][0] == "task.due"
    assert sent[0][1]["title"] == "Report"
    assert (
        due_tasks.report_due(
            window_end, window_end + timedelta(minutes=5), lambda *_: None
        )
        == 0
    )


@pytest.fixture
def client(notification_db: SessionFactory) -> TestClient:
    """
    Serve the notification routes

    Args:
        notification_db (SessionFactory): test database
    Returns:
        TestClient: client
    """
    app = FastAPI()
    app.include_router(views.notifications.router)
    return TestClient(app)


def test_catalog_lists_builtin_events_and_kinds(client: TestClient) -> None:
    """
    Describe built-in events and endpoint kinds

    Args:
        client (TestClient): client
    Returns:
        None
    """
    body = client.get("/notifications/catalog").json()
    keys = [event["key"] for event in body["events"]]
    assert "mail.received" in keys
    assert "notification.test" not in keys
    assert {kind["key"] for kind in body["endpoint_kinds"]} >= {
        "ntfy",
        "email",
        "webhook",
    }


def test_endpoint_test_reports_the_delivery_and_logs_it(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Reject incomplete endpoints, send a test to a valid draft and log it

    Args:
        client (TestClient): client
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    http = client

    def refuse(endpoint: Endpoint, message: Message, event: Event) -> None:
        """
        Refuse every message

        Args:
            endpoint (Endpoint): endpoint
            message (Message): text
            event (Event): event
        Returns:
            None
        Raises:
            DeliveryError: always
        """
        raise DeliveryError("HTTP 401: bad token")

    monkeypatch.setattr(views.notifications, "deliver", refuse)
    bad = {**DISCORD, "options": {"url": "not-a-url"}}
    assert http.post("/notifications/endpoints/test", json=bad).status_code == 400
    result = http.post("/notifications/endpoints/test", json=DISCORD).json()
    assert result == {"delivered": False, "error": "HTTP 401: bad token"}
    log = http.get("/notifications/log").json()
    assert log["total"] == 1
    assert [(row["endpoint"], row["delivered"]) for row in log["items"]] == [
        ("Discord", False)
    ]
    assert http.get("/notifications/log?offset=1").json() == {"total": 1, "items": []}
    assert http.delete("/notifications/log").status_code == 200
    assert http.get("/notifications/log").json() == {"total": 0, "items": []}


def test_long_messages_stay_whole_except_on_discord() -> None:
    """
    Keep a long digest whole up to the bell, crop it at a line end for Discord only

    Returns:
        None
    """
    summary = "\n".join(f"📬 line {index} " + "x" * 40 for index in range(150))
    event = make_event("digest.daily", {"date": "Tuesday", "summary": summary})
    route = parse_routes([route_with(events=["digest.daily"], title="", message="")])[0]
    message = compose(route, event)
    assert message.body == summary
    stored: list[str] = []
    endpoint = parse_endpoints(defaults.DEFAULT_ENDPOINTS)[0]
    deliver(endpoint, message, event, bell=lambda e, t, body, p: stored.append(body))
    assert stored == [summary]
    discord = build_call(parse_endpoints([DISCORD])[0], message, event)
    description = str(discord.json_body["embeds"][0]["description"])  # type: ignore[index]
    assert len(description) <= DISCORD_MAX_DESCRIPTION_CHARS
    assert description.endswith("\n…")
    assert summary.startswith(description[:-2])


def test_web_push_shows_mail_sender_subject_and_content() -> None:
    """
    Title a mail push `📧 from: <sender>`, body the mail subject

    Returns:
        None
    """
    endpoint = parse_endpoints(
        [{"id": "push-1", "name": "Devices", "kind": "webpush", "options": {}}]
    )[0]
    event = Event(
        "mail.received",
        {"sender_name": "Boss", "subject": "Budget", "snippet": "Numbers inside"},
    )
    pushed: list[tuple[str, str]] = []
    deliver(
        endpoint,
        Message("Mail from Boss", "Budget", "normal"),
        event,
        push=lambda key, title, body, priority, url: pushed.append((title, body)),
    )
    assert pushed == [("📧 from: Boss", "Budget")]
