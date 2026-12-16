"""Deliver a rendered message to one endpoint."""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from html import escape

import requests
from sqlalchemy.exc import SQLAlchemyError

from controllers.notifications import inbox, web_push
from controllers.notifications.config import (
    APP_ENDPOINT_KIND,
    WEB_PUSH_ENDPOINT_KIND,
    Endpoint,
)
from controllers.notifications.events import MAIL_RECEIVED, Event
from controllers.notifications.links import link_of
from controllers.notifications.routing import Message
from controllers.notifications.style import (
    APP_NAME,
    footer_of,
    label_of,
    style_of,
)

REQUEST_TIMEOUT_SECONDS = 15
MAX_ERROR_CHARS = 300
NTFY_PRIORITIES = {"low": 2, "normal": 3, "high": 5}
GOTIFY_PRIORITIES = {"low": 2, "normal": 5, "high": 8}
TELEGRAM_API = "https://api.telegram.org"
EMAIL_SUBJECT_PREFIX = "[AthenaCognis] "
APP_ICON_PATH = "/logo.png"
# Discord caps an embed description at 4096 characters.
DISCORD_MAX_DESCRIPTION_CHARS = 4_096
ELLIPSIS_LINE = "\n…"
# Slack section text limit is 3000 characters.
SLACK_MAX_TEXT_CHARS = 3_000
# Telegram caps a message at 4096 characters; room left for HTML escapes.
TELEGRAM_MAX_BODY_CHARS = 3_500
MAIL_SIGNATURE = "\n\n-- \n"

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
PushSender = Callable[[str, str, str, str, str], None]


def crop_lines(text: str, limit: int) -> str:
    """
    Cut a multi-line text to a length at a line end, for channels with a size cap

    Args:
        text (str): text
        limit (int): longest length
    Returns:
        str: text, ending with an ellipsis line when cut
    """
    if len(text) <= limit:
        return text
    kept = text[: limit - len(ELLIPSIS_LINE)]
    return (kept.rsplit("\n", 1)[0] if "\n" in kept else kept) + ELLIPSIS_LINE


def _with_emoji(title: str, event: Event) -> str:
    """
    Prefix a title with the event emoji, for channels without their own icon

    Args:
        title (str): title
        event (Event): event
    Returns:
        str: `<emoji> <title>`
    """
    return f"{style_of(event.key).emoji} {title}"


def _ntfy(endpoint: Endpoint, message: Message, event: Event) -> HttpCall:
    """
    Build an ntfy JSON publish call (UTF-8 titles, emoji tag, tap opens the app)

    Args:
        endpoint (Endpoint): ntfy endpoint
        message (Message): text
        event (Event): event (emoji tag)
    Returns:
        HttpCall: call
    """
    options = endpoint.options
    body: dict[str, object] = {
        "topic": options["topic"],
        "title": message.title,
        "message": message.body or message.title,
        "priority": NTFY_PRIORITIES[message.priority],
        "tags": [style_of(event.key).ntfy_tag],
    }
    app_url = options.get("click", "").rstrip("/")
    if app_url:
        body["click"] = app_url
        body["icon"] = f"{app_url}{APP_ICON_PATH}"
    token = options.get("token", "")
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return HttpCall(options["server"].rstrip("/"), json_body=body, headers=headers)


def _gotify(endpoint: Endpoint, message: Message, event: Event) -> HttpCall:
    """
    Build a Gotify message call (emoji title, tap opens the app)

    Args:
        endpoint (Endpoint): Gotify endpoint
        message (Message): text
        event (Event): event (emoji)
    Returns:
        HttpCall: call
    """
    options = endpoint.options
    body: dict[str, object] = {
        "title": _with_emoji(message.title, event),
        "message": message.body or message.title,
        "priority": GOTIFY_PRIORITIES[message.priority],
    }
    app_url = options.get("click", "").rstrip("/")
    if app_url:
        body["extras"] = {"client::notification": {"click": {"url": app_url}}}
    url = f"{options['server'].rstrip('/')}/message"
    return HttpCall(url, json_body=body, headers={"X-Gotify-Key": options["token"]})


def _discord(endpoint: Endpoint, message: Message, event: Event) -> HttpCall:
    """
    Build a Discord webhook call: one embed with the event color and a footer

    Args:
        endpoint (Endpoint): Discord endpoint
        message (Message): text
        event (Event): event (color, emoji, footer)
    Returns:
        HttpCall: call
    """
    embed: dict[str, object] = {
        "title": _with_emoji(message.title, event),
        "color": style_of(event.key).color,
        "footer": {"text": footer_of(event.key)},
        "timestamp": datetime.now(UTC).isoformat(),
    }
    if message.body:
        embed["description"] = crop_lines(message.body, DISCORD_MAX_DESCRIPTION_CHARS)
    body: dict[str, object] = {"username": APP_NAME, "embeds": [embed]}
    return HttpCall(endpoint.options["url"], json_body=body)


def _slack_escape(text: str) -> str:
    """
    Escape the characters Slack mrkdwn treats as markup

    Args:
        text (str): raw text
    Returns:
        str: escaped text
    """
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _slack(endpoint: Endpoint, message: Message, event: Event) -> HttpCall:
    """
    Build a Slack incoming webhook call: colored attachment, bold title, footer

    Args:
        endpoint (Endpoint): Slack endpoint
        message (Message): text
        event (Event): event (color, emoji, footer)
    Returns:
        HttpCall: call
    """
    title = _with_emoji(message.title, event)
    text = f"*{_slack_escape(title)}*\n{_slack_escape(message.body)}".strip()
    blocks: list[dict[str, object]] = [
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": text[:SLACK_MAX_TEXT_CHARS]},
        },
        {
            "type": "context",
            "elements": [{"type": "mrkdwn", "text": footer_of(event.key)}],
        },
    ]
    attachment = {"color": style_of(event.key).hex_color, "blocks": blocks}
    return HttpCall(
        endpoint.options["url"], json_body={"text": title, "attachments": [attachment]}
    )


def _telegram(endpoint: Endpoint, message: Message, event: Event) -> HttpCall:
    """
    Build a Telegram bot sendMessage call: emoji, bold title (low priority = silent)

    Args:
        endpoint (Endpoint): Telegram endpoint
        message (Message): text
        event (Event): event (emoji)
    Returns:
        HttpCall: call
    """
    options = endpoint.options
    title = escape(_with_emoji(message.title, event), quote=False)
    text = (
        f"<b>{title}</b>\n{escape(message.body[:TELEGRAM_MAX_BODY_CHARS], quote=False)}"
    )
    body: dict[str, object] = {
        "chat_id": options["chat_id"],
        "text": text.strip(),
        "parse_mode": "HTML",
        "link_preview_options": {"is_disabled": True},
        "disable_notification": message.priority == "low",
    }
    return HttpCall(
        f"{TELEGRAM_API}/bot{options['bot_token']}/sendMessage", json_body=body
    )


def _webhook(endpoint: Endpoint, message: Message, event: Event) -> HttpCall:
    """
    Build a generic JSON webhook call carrying the event, its fields and its look

    Args:
        endpoint (Endpoint): webhook endpoint
        message (Message): text
        event (Event): event
    Returns:
        HttpCall: call
    """
    style = style_of(event.key)
    body: dict[str, object] = {
        "event": event.key,
        "label": label_of(event.key),
        "title": message.title,
        "message": message.body,
        "priority": message.priority,
        "emoji": style.emoji,
        "color": style.hex_color,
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


def push_to_devices(
    event: str, title: str, body: str, priority: str, url: str
) -> None:
    """
    Push a message to every browser subscribed to Web Push

    Args:
        event (str): event key
        title (str): title
        body (str): body
        priority (str): low, normal or high
        url (str): app path opened on tap
    Raises:
        DeliveryError: when no device received it or the database fails
    """
    try:
        web_push.push_all(title, body, event, priority, url)
    except web_push.PushError as error:
        raise DeliveryError(str(error)[:MAX_ERROR_CHARS]) from error
    except SQLAlchemyError as error:
        raise DeliveryError(f"Database error: {error}"[:MAX_ERROR_CHARS]) from error


def _push_text(message: Message, event: Event) -> tuple[str, str]:
    """
    Title and body of a Web Push (a received mail shows its sender, then its subject)

    Args:
        message (Message): text
        event (Event): event (mail fields)
    Returns:
        tuple[str, str]: title, body
    """
    if event.key != MAIL_RECEIVED:
        return _with_emoji(message.title, event), message.body
    sender = event.fields.get("sender_name") or event.fields.get("sender", "")
    return _with_emoji(f"from: {sender}", event), event.fields.get("subject", "")


def _mail_body(message: Message, event: Event) -> str:
    """
    Plain text body of a notification mail, with a signature footer

    Args:
        message (Message): text
        event (Event): event (footer)
    Returns:
        str: body
    """
    return f"{message.body or message.title}{MAIL_SIGNATURE}{footer_of(event.key)}"


def deliver(
    endpoint: Endpoint,
    message: Message,
    event: Event,
    post: Poster = http_post,
    mail: MailSender = send_mail,
    bell: BellStore = store_in_app,
    push: PushSender = push_to_devices,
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
        push (PushSender): Web Push sender
    Raises:
        DeliveryError: when the endpoint refuses or cannot be reached
    """
    if endpoint.kind == APP_ENDPOINT_KIND:
        bell(event.key, message.title, message.body, message.priority)
        return
    if endpoint.kind == WEB_PUSH_ENDPOINT_KIND:
        title, body = _push_text(message, event)
        push(event.key, title, body, message.priority, link_of(event))
        return
    if endpoint.kind == "email":
        subject = f"{EMAIL_SUBJECT_PREFIX}{_with_emoji(message.title, event)}"
        mail(
            endpoint.options["account_id"],
            endpoint.options["to"],
            subject,
            _mail_body(message, event),
        )
        return
    post(build_call(endpoint, message, event))
