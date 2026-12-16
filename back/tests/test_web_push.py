import base64
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import views.notifications
from controllers.notifications import web_push
from controllers.notifications.config import parse_endpoint
from controllers.notifications.events import Event
from controllers.notifications.links import link_of
from controllers.notifications.routing import Message
from controllers.notifications.senders import DeliveryError, deliver, push_to_devices
from controllers.notifications.web_push import (
    PushError,
    Subscription,
    SubscriptionGone,
)
from conftest import SessionFactory

PHONE = Subscription("https://push.apple.com/abc", "p256-key", "auth-key", "iPhone")
LAPTOP = Subscription("https://fcm.googleapis.com/xyz", "p256-2", "auth-2")
UNCOMPRESSED_POINT_BYTES = 65


@pytest.fixture
def push_db(
    session_factory: SessionFactory, monkeypatch: pytest.MonkeyPatch
) -> SessionFactory:
    """
    Point the Web Push module to the test database

    Args:
        session_factory (SessionFactory): test database
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        SessionFactory: test database
    """
    monkeypatch.setattr(web_push, "get_db", session_factory)
    return session_factory


@pytest.fixture
def client(push_db: SessionFactory) -> TestClient:
    """
    Build a client of the notification routes

    Args:
        push_db (SessionFactory): test database
    Returns:
        TestClient: client
    """
    app = FastAPI()
    app.include_router(views.notifications.router)
    return TestClient(app)


def test_public_key_is_created_once_and_is_a_p256_point(push_db: SessionFactory) -> None:
    """
    Generate the VAPID key on first use, then reuse it
    """
    first = web_push.public_key()
    assert web_push.public_key() == first
    raw = base64.urlsafe_b64decode(first + "=" * (-len(first) % 4))
    assert len(raw) == UNCOMPRESSED_POINT_BYTES


def test_subscribe_replaces_keys_of_a_known_endpoint(push_db: SessionFactory) -> None:
    """
    Store one row per endpoint, updated on resubscribe
    """
    web_push.subscribe(PHONE)
    web_push.subscribe(Subscription(PHONE.endpoint, "new-key", "new-auth", "iPhone"))
    web_push.subscribe(LAPTOP)
    stored = {item.endpoint: item for item in web_push.subscriptions()}
    assert len(stored) == 2
    assert stored[PHONE.endpoint].p256dh == "new-key"


def test_subscribe_refuses_plain_http(push_db: SessionFactory) -> None:
    """
    Reject an endpoint that is not HTTPS
    """
    with pytest.raises(ValueError):
        web_push.subscribe(Subscription("http://evil/push", "k", "a"))


def test_push_all_forgets_gone_devices(push_db: SessionFactory) -> None:
    """
    Drop a subscription the push service answers 410 for, keep delivering to others
    """
    web_push.subscribe(PHONE)
    web_push.subscribe(LAPTOP)
    sent: list[dict[str, str]] = []

    def fake_send(subscription: Subscription, data: str, priority: str) -> None:
        if subscription.endpoint == PHONE.endpoint:
            raise SubscriptionGone(subscription.endpoint)
        sent.append(json.loads(data))

    web_push.push_all("Title", "Body", "mail.received", "high", "/mail", fake_send)
    assert sent == [
        {"title": "Title", "body": "Body", "tag": "mail.received", "url": "/mail"}
    ]
    assert [item.endpoint for item in web_push.subscriptions()] == [LAPTOP.endpoint]


def test_push_all_without_device_fails(push_db: SessionFactory) -> None:
    """
    Report a failure when no device is subscribed
    """
    with pytest.raises(PushError, match="No device"):
        web_push.push_all("T", "B", "test", "normal", "/", lambda *_: None)


def test_push_all_reports_the_error_when_every_device_fails(
    push_db: SessionFactory,
) -> None:
    """
    Raise the push service error when no device received the message
    """
    web_push.subscribe(PHONE)

    def refuse(subscription: Subscription, data: str, priority: str) -> None:
        raise PushError("HTTP 403")

    with pytest.raises(PushError, match="403"):
        web_push.push_all("T", "B", "test", "normal", "/", refuse)


def test_push_sender_turns_errors_into_delivery_errors(push_db: SessionFactory) -> None:
    """
    Report a push failure as a delivery error of the endpoint
    """
    with pytest.raises(DeliveryError, match="No device"):
        push_to_devices("test", "T", "B", "normal", "/")


def test_deliver_routes_webpush_endpoints_to_the_push_sender() -> None:
    """
    Send a webpush endpoint message through the push sender, emoji in the title
    """
    endpoint = parse_endpoint({"id": "p", "name": "Phones", "kind": "webpush"})
    assert endpoint is not None
    pushed: list[tuple[str, str, str, str, str]] = []
    deliver(
        endpoint,
        Message("New mail", "From boss", "high"),
        Event("mail.received", {"message_id": "m 1"}),
        push=lambda *args: pushed.append(args),
    )
    assert len(pushed) == 1
    event, title, body, priority, url = pushed[0]
    assert (event, body, priority) == ("mail.received", "From boss", "high")
    assert url == "/mail?open=m+1"
    assert title.endswith("New mail")


def test_routes_subscribe_and_unsubscribe(client: TestClient) -> None:
    """
    Store then forget a device through the HTTP routes
    """
    assert client.get("/notifications/push/key").json()["public_key"]
    body = {"endpoint": PHONE.endpoint, "keys": {"p256dh": "k", "auth": "a"}}
    assert client.post("/notifications/push/subscribe", json=body).status_code == 200
    assert len(web_push.subscriptions()) == 1
    response = client.post("/notifications/push/unsubscribe", json={"endpoint": PHONE.endpoint})
    assert response.status_code == 200
    assert web_push.subscriptions() == []


def test_route_subscribe_rejects_http(client: TestClient) -> None:
    """
    Answer 400 for a non-HTTPS endpoint
    """
    body = {"endpoint": "http://x", "keys": {"p256dh": "k", "auth": "a"}}
    assert client.post("/notifications/push/subscribe", json=body).status_code == 400


@pytest.mark.parametrize(
    ("key", "fields", "expected"),
    [
        ("mail.received", {"message_id": "abc"}, "/mail?open=abc"),
        ("mail.rule_matched", {"message_id": ""}, "/mail"),
        ("task.due", {"task_id": "t-1"}, "/work?task=t-1"),
        ("job.failed", {}, "/jobs"),
        ("digest.daily", {}, "/home"),
        ("custom.unknown", {}, "/home"),
    ],
)
def test_link_of_opens_the_event_page(
    key: str, fields: dict[str, str], expected: str
) -> None:
    """
    Pick the app page, and the exact item when known, a notification opens
    """
    assert link_of(Event(key, fields)) == expected
