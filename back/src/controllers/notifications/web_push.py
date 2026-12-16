"""Web Push: VAPID keys, device subscriptions and delivery to every subscribed browser."""

import base64
import hashlib
import json
import logging
import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

import requests
from cryptography.hazmat.primitives import serialization
from py_vapid import Vapid01
from pywebpush import WebPushException, webpush
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from db import get_db
from db.models import PushSubscription, Setting

VAPID_SETTING_KEY = "web_push_vapid_pem"
# Settings rows store typed text; "str:" marks a plain string (views.settings.parse_value).
SETTING_STRING_PREFIX = "str:"
# Push services (Apple above all) want a reachable contact in the VAPID claims.
VAPID_CONTACT = os.getenv(
    "WEB_PUSH_CONTACT", "mailto:athenacognis@users.noreply.github.com"
)
# Undelivered messages expire after a day (phone off, no network).
PUSH_TTL_SECONDS = 86_400
PUSH_TIMEOUT_SECONDS = 15
# Push services answer these when a subscription is gone for good.
GONE_STATUSES = (404, 410)
URGENCY_BY_PRIORITY = {"low": "low", "normal": "normal", "high": "high"}
MAX_KEY_CHARS = 255
MAX_AGENT_CHARS = 255
MAX_ERROR_CHARS = 300
HTTPS_SCHEME = "https://"
# Some push payload limits sit near 4 KB; the body is cut well below.
MAX_PUSH_BODY_CHARS = 1_500

PushCall = Callable[["Subscription", str, str], None]

logger = logging.getLogger(__name__)


class PushError(RuntimeError):
    """No subscribed device received a push."""


class SubscriptionGone(RuntimeError):
    """The push service dropped a subscription (uninstalled, permission revoked)."""


@dataclass(frozen=True)
class Subscription:
    """One browser subscription, as the Push API gives it."""

    endpoint: str
    p256dh: str
    auth: str
    user_agent: str = ""

    def info(self) -> dict[str, object]:
        """
        Build the subscription mapping pywebpush expects

        Args:
            None
        Returns:
            dict[str, object]: endpoint and keys
        """
        return {"endpoint": self.endpoint, "keys": {"p256dh": self.p256dh, "auth": self.auth}}


def validate(subscription: Subscription) -> None:
    """
    Check a subscription sent by the browser

    Args:
        subscription (Subscription): subscription
    Raises:
        ValueError: when the endpoint is not HTTPS or a key is missing or too long
    """
    if not subscription.endpoint.startswith(HTTPS_SCHEME):
        raise ValueError("Push endpoint must be an https:// URL.")
    for key in (subscription.p256dh, subscription.auth):
        if not key or len(key) > MAX_KEY_CHARS:
            raise ValueError("Push subscription keys are missing or invalid.")


def endpoint_hash(endpoint: str) -> str:
    """
    Hash an endpoint URL into a fixed-length unique key

    Args:
        endpoint (str): push endpoint URL
    Returns:
        str: SHA-256 hex digest
    """
    return hashlib.sha256(endpoint.encode()).hexdigest()


def _stored_pem(db: Session) -> str | None:
    """
    Read the stored VAPID private key

    Args:
        db (Session): open session
    Returns:
        str | None: PEM text, None when never created
    """
    row = db.get(Setting, VAPID_SETTING_KEY)
    if row is None:
        return None
    return str(row.value).removeprefix(SETTING_STRING_PREFIX)


def _create_pem(db: Session) -> str:
    """
    Generate and store a new VAPID private key

    Args:
        db (Session): open session
    Returns:
        str: PEM text
    """
    vapid = Vapid01()
    vapid.generate_keys()
    pem = vapid.private_pem().decode()
    db.add(Setting(key=VAPID_SETTING_KEY, value=f"{SETTING_STRING_PREFIX}{pem}"))
    db.commit()
    logger.info("Generated the Web Push VAPID key.")
    return pem


def vapid_key() -> Vapid01:
    """
    Load the VAPID key, creating it on first use

    Args:
        None
    Returns:
        Vapid01: signing key
    """
    with get_db() as db:
        pem = _stored_pem(db) or _create_pem(db)
    return Vapid01.from_pem(pem.encode())


def public_key() -> str:
    """
    Give the VAPID public key in the form PushManager.subscribe expects

    Args:
        None
    Returns:
        str: base64url uncompressed P-256 point, no padding
    """
    raw = vapid_key().public_key.public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def subscribe(subscription: Subscription) -> None:
    """
    Store a browser subscription, replacing its keys when already known

    Args:
        subscription (Subscription): subscription
    Raises:
        ValueError: when the subscription is invalid
    """
    validate(subscription)
    digest = endpoint_hash(subscription.endpoint)
    with get_db() as db:
        row = db.scalar(
            select(PushSubscription).where(PushSubscription.endpoint_hash == digest)
        )
        if row is None:
            row = PushSubscription(
                endpoint_hash=digest,
                endpoint=subscription.endpoint,
                created=datetime.now(UTC).replace(tzinfo=None),
            )
            db.add(row)
        row.p256dh = subscription.p256dh
        row.auth = subscription.auth
        row.user_agent = subscription.user_agent[:MAX_AGENT_CHARS]
        db.commit()


def unsubscribe(endpoint: str) -> None:
    """
    Forget a browser subscription (unknown endpoints are ignored)

    Args:
        endpoint (str): push endpoint URL
    """
    with get_db() as db:
        db.execute(
            delete(PushSubscription).where(
                PushSubscription.endpoint_hash == endpoint_hash(endpoint)
            )
        )
        db.commit()


def subscriptions() -> list[Subscription]:
    """
    List every stored subscription

    Args:
        None
    Returns:
        list[Subscription]: subscriptions
    """
    with get_db() as db:
        rows = db.scalars(select(PushSubscription)).all()
        return [
            Subscription(row.endpoint, row.p256dh, row.auth, row.user_agent)
            for row in rows
        ]


def payload(title: str, body: str, tag: str, url: str) -> str:
    """
    Build the JSON the service worker turns into a notification

    Args:
        title (str): title
        body (str): body
        tag (str): event key (same tag = newer notification replaces older)
        url (str): app path opened on tap
    Returns:
        str: JSON text
    """
    return json.dumps(
        {"title": title, "body": body[:MAX_PUSH_BODY_CHARS], "tag": tag, "url": url}
    )


def send_one(subscription: Subscription, data: str, priority: str) -> None:
    """
    Push one message to one browser

    Args:
        subscription (Subscription): subscription
        data (str): JSON payload
        priority (str): low, normal or high
    Raises:
        SubscriptionGone: when the push service dropped the subscription
        PushError: on any other refusal or network error
    """
    try:
        webpush(
            subscription.info(),
            data=data,
            vapid_private_key=vapid_key(),
            vapid_claims={"sub": VAPID_CONTACT},
            ttl=PUSH_TTL_SECONDS,
            timeout=PUSH_TIMEOUT_SECONDS,
            headers={"Urgency": URGENCY_BY_PRIORITY.get(priority, "normal")},
        )
    except WebPushException as error:
        status = error.response.status_code if error.response is not None else 0
        if status in GONE_STATUSES:
            raise SubscriptionGone(subscription.endpoint) from error
        raise PushError(str(error)[:MAX_ERROR_CHARS]) from error
    except requests.RequestException as error:
        raise PushError(f"Network error: {error}"[:MAX_ERROR_CHARS]) from error


def push_to(
    targets: Sequence[Subscription], data: str, priority: str, send: PushCall
) -> tuple[int, list[str], list[str]]:
    """
    Push a message to several browsers, one failure never stopping the others

    Args:
        targets (Sequence[Subscription]): subscriptions
        data (str): JSON payload
        priority (str): low, normal or high
        send (PushCall): sender of one push
    Returns:
        tuple[int, list[str], list[str]]: delivered count, errors, gone endpoints
    """
    delivered = 0
    errors: list[str] = []
    gone: list[str] = []
    for subscription in targets:
        try:
            send(subscription, data, priority)
            delivered += 1
        except SubscriptionGone:
            gone.append(subscription.endpoint)
        except PushError as error:
            errors.append(str(error))
    return delivered, errors, gone


def push_all(
    title: str,
    body: str,
    tag: str,
    priority: str,
    url: str,
    send: PushCall = send_one,
) -> None:
    """
    Push a notification to every subscribed browser, forgetting dropped ones

    Args:
        title (str): title
        body (str): body
        tag (str): event key
        priority (str): low, normal or high
        url (str): app path opened on tap
        send (PushCall): sender of one push
    Raises:
        PushError: when no browser is subscribed or none received it
    """
    targets = subscriptions()
    if not targets:
        raise PushError("No device subscribed: enable push on a device first.")
    delivered, errors, gone = push_to(targets, payload(title, body, tag, url), priority, send)
    for endpoint in gone:
        unsubscribe(endpoint)
    if delivered:
        return
    if errors:
        raise PushError(errors[0])
    raise PushError("Every subscribed device was gone: enable push again.")
