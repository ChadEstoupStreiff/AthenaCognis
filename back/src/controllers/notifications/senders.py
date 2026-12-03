"""Deliver a rendered message to one endpoint."""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime

import requests
from sqlalchemy.exc import SQLAlchemyError

from controllers.notifications import inbox
from controllers.notifications.config import APP_ENDPOINT_KIND, Endpoint
from controllers.notifications.events import Event
from controllers.notifications.routing import Message

REQUEST_TIMEOUT_SECONDS = 15
MAX_ERROR_CHARS = 300
NTFY_PRIORITIES = {"low": 2, "normal": 3, "high": 5}
GOTIFY_PRIORITIES = {"low": 2, "normal": 5, "high": 8}
TELEGRAM_API = "https://api.telegram.org"
EMAIL_SUBJECT_PREFIX = "[AthenaCognis] "

logger = logging.getLogger(__name__)


class DeliveryError(RuntimeError):
    """An endpoint refused or could not receive a message."""


@dataclass(frozen=True)
class HttpCall:
    """One HTTP POST that delivers a message."""

    url: str
    json_body: dict[str, object]
    headers: dict[str, str] = field(default_factory=dict)


Poster = Callable[[HttpCall], None]
MailSender = Callable[[str, str, str, str], None]
BellStore = Callable[[str, str, str, str], None]


def _ntfy(endpoint: Endpoint, message: Message, event: Event) -> HttpCall:
    """
    Build an ntfy JSON publish call (UTF-8 titles, unlike the header form)

    Args:
        endpoint (Endpoint): ntfy endpoint
        message (Message): text
        event (Event): event (tag)
    Returns:
        HttpCall: call
    """
    options = endpoint.options
    body: dict[str, object] = {
        "topic": options["topic"],
        "title": message.title,
        "message": message.body or message.title,
        "priority": NTFY_PRIORITIES[message.priority],
        "tags": [event.key],
    }
    token = options.get("token", "")
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return HttpCall(options["server"].rstrip("/"), json_body=body, headers=headers)


def _gotify(endpoint: Endpoint, message: Message, event: Event) -> HttpCall:
    """
    Build a Gotify message call

    Args:
        endpoint (Endpoint): Gotify endpoint
        message (Message): text
        event (Event): event (unused, same signature as the others)
    Returns:
        HttpCall: call
    """
    options = endpoint.options
    body: dict[str, object] = {
        "title": message.title,
        "message": message.body or message.title,
        "priority": GOTIFY_PRIORITIES[message.priority],
    }
    url = f"{options['server'].rstrip('/')}/message"
    return HttpCall(url, json_body=body, headers={"X-Gotify-Key": options["token"]})


def _discord(endpoint: Endpoint, message: Message, event: Event) -> HttpCall:
    """
    Build a Discord webhook call

    Args:
        endpoint (Endpoint): Discord endpoint
        message (Message): text
        event (Event): event (unused)
    Returns:
        HttpCall: call
    """
    content = f"**{message.title}**\n{message.body}".strip()
    return HttpCall(endpoint.options["url"], json_body={"content": content})


def _slack(endpoint: Endpoint, message: Message, event: Event) -> HttpCall:
    """
    Build a Slack incoming webhook call

    Args:
        endpoint (Endpoint): Slack endpoint
        message (Message): text
        event (Event): event (unused)
    Returns:
        HttpCall: call
    """
    text = f"*{message.title}*\n{message.body}".strip()
    return HttpCall(endpoint.options["url"], json_body={"text": text})


def _telegram(endpoint: Endpoint, message: Message, event: Event) -> HttpCall:
    """
    Build a Telegram bot sendMessage call (low priority = silent)

    Args:
        endpoint (Endpoint): Telegram endpoint
        message (Message): text
        event (Event): event (unused)
    Returns:
        HttpCall: call
    """
    options = endpoint.options
    body: dict[str, object] = {
        "chat_id": options["chat_id"],
        "text": f"{message.title}\n{message.body}".strip(),
        "disable_notification": message.priority == "low",
    }
    return HttpCall(
        f"{TELEGRAM_API}/bot{options['bot_token']}/sendMessage", json_body=body
    )


def _webhook(endpoint: Endpoint, message: Message, event: Event) -> HttpCall:
    """
    Build a generic JSON webhook call carrying the event and its fields

    Args:
        endpoint (Endpoint): webhook endpoint
        message (Message): text
        event (Event): event
    Returns:
        HttpCall: call
    """
    body: dict[str, object] = {
        "event": event.key,
        "title": message.title,
        "message": message.body,
        "priority": message.priority,
        "fields": event.fields,
        "sent_at": datetime.now(UTC).isoformat(),
    }
    authorization = endpoint.options.get("authorization", "")
    headers = {"Authorization": authorization} if authorization else {}
    return HttpCall(endpoint.options["url"], json_body=body, headers=headers)


HTTP_BUILDERS: dict[str, Callable[[Endpoint, Message, Event], HttpCall]] = {
    "ntfy": _ntfy,
    "gotify": _gotify,
    "discord": _discord,
    "slack": _slack,
    "telegram": _telegram,
    "webhook": _webhook,
}


def build_call(endpoint: Endpoint, message: Message, event: Event) -> HttpCall:
    """
    Build the HTTP call of an HTTP endpoint

    Args:
        endpoint (Endpoint): endpoint
        message (Message): text
        event (Event): event
    Returns:
        HttpCall: call
    Raises:
        DeliveryError: when the endpoint kind is not delivered over HTTP
    """
    builder = HTTP_BUILDERS.get(endpoint.kind)
    if builder is None:
        raise DeliveryError(f"{endpoint.kind} is not an HTTP endpoint.")
    return builder(endpoint, message, event)


def http_post(call: HttpCall) -> None:
    """
    Send an HTTP call

    Args:
        call (HttpCall): call
    Raises:
        DeliveryError: on a network error or a non-2xx answer
    """
    try:
        response = requests.post(
            call.url,
            json=call.json_body,
            headers=call.headers,
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
    except requests.RequestException as error:
        raise DeliveryError(f"Network error: {error}"[:MAX_ERROR_CHARS]) from error
    if not response.ok:
        detail = response.text.strip()[:MAX_ERROR_CHARS]
        raise DeliveryError(f"HTTP {response.status_code}: {detail}")


def send_mail(account_id: str, to: str, subject: str, body: str) -> None:
    """
    Send a notification mail from one of the user's accounts

    Args:
        account_id (str): sending account
        to (str): recipient
        subject (str): subject
        body (str): plain text body
    Raises:
        DeliveryError: when the account is unknown or the server refuses
    """
    # Imported here: the mail package pulls in the database and the mail clients.
    from controllers.mail import service, store
    from controllers.mail.imap_client import MailServerError

    request = service.SendRequest(
        account_id=account_id, to=[to], cc=[], subject=subject, body=body
    )
    try:
        service.send(request)
    except (MailServerError, store.NotFoundError) as error:
        raise DeliveryError(str(error)[:MAX_ERROR_CHARS]) from error


def store_in_app(event: str, title: str, body: str, priority: str) -> None:
    """
    Put a message in the in-app bell

    Args:
        event (str): event key
        title (str): title
        body (str): body
        priority (str): low, normal or high
    Raises:
        DeliveryError: when the database cannot be written
    """
    try:
        inbox.store(event, title, body, priority)
    except SQLAlchemyError as error:
        raise DeliveryError(f"Database error: {error}"[:MAX_ERROR_CHARS]) from error


def deliver(
    endpoint: Endpoint,
    message: Message,
    event: Event,
    post: Poster = http_post,
    mail: MailSender = send_mail,
    bell: BellStore = store_in_app,
) -> None:
    """
    Deliver a message to an endpoint

    Args:
        endpoint (Endpoint): endpoint
        message (Message): text
        event (Event): event
        post (Poster): HTTP sender
        mail (MailSender): mail sender
        bell (BellStore): in-app bell writer
    Raises:
        DeliveryError: when the endpoint refuses or cannot be reached
    """
    if endpoint.kind == APP_ENDPOINT_KIND:
        bell(event.key, message.title, message.body, message.priority)
        return
    if endpoint.kind == "email":
        subject = f"{EMAIL_SUBJECT_PREFIX}{message.title}"
        mail(
            endpoint.options["account_id"],
            endpoint.options["to"],
            subject,
            message.body,
        )
        return
    post(build_call(endpoint, message, event))
