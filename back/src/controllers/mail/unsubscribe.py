"""Unsubscribe from mailing lists (List-Unsubscribe, RFC 2369; one-click, RFC 8058)."""

import ipaddress
import re
import socket
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal
from urllib.parse import parse_qs, unquote, urlsplit

from controllers.mail import outbox, service, store
from controllers.mail.parser import parse_raw_message

ANGLE_URI = re.compile(r"<([^<>]+)>")
ONE_CLICK_VALUE = "list-unsubscribe=one-click"
ONE_CLICK_BODY = b"List-Unsubscribe=One-Click"
WEB_SCHEMES = ("http", "https")
REQUEST_TIMEOUT_SECONDS = 10
DEFAULT_SUBJECT = "unsubscribe"
HTTP_ERROR_MIN = 400

UnsubscribeMethod = Literal["one_click", "mailto", "link"]


class NoUnsubscribeError(LookupError):
    """The message carries no usable List-Unsubscribe header."""


class UnsubscribeFailedError(Exception):
    """The list server refused or could not be reached."""


@dataclass(frozen=True)
class MailtoTarget:
    """Address and content of an unsubscribe-by-mail request."""

    address: str
    subject: str
    body: str


@dataclass(frozen=True)
class UnsubscribeOptions:
    """Ways a list offers to unsubscribe."""

    web_url: str | None
    mailto: MailtoTarget | None
    one_click: bool


@dataclass(frozen=True)
class UnsubscribeResult:
    """How the unsubscribe was done (link: the user must open `url`)."""

    method: UnsubscribeMethod
    url: str | None = None


Poster = Callable[[str], None]


def parse_mailto(uri: str) -> MailtoTarget | None:
    """
    Read a mailto: URI (address, subject and body parameters)

    Args:
        uri (str): mailto URI
    Returns:
        MailtoTarget | None: target, None when no address
    """
    parts = urlsplit(uri)
    address = unquote(parts.path).strip()
    if "@" not in address:
        return None
    params = parse_qs(parts.query)
    subject = params.get("subject", [DEFAULT_SUBJECT])[0] or DEFAULT_SUBJECT
    return MailtoTarget(address, subject, params.get("body", [""])[0])


def parse_options(header: str | None, post_header: str | None) -> UnsubscribeOptions:
    """
    Read the List-Unsubscribe headers (first web link and first mailto kept)

    Args:
        header (str | None): List-Unsubscribe value
        post_header (str | None): List-Unsubscribe-Post value
    Returns:
        UnsubscribeOptions: options (both None when the list offers nothing usable)
    """
    web_url: str | None = None
    mailto: MailtoTarget | None = None
    for uri in ANGLE_URI.findall(header or ""):
        uri = uri.strip()
        scheme = urlsplit(uri).scheme.lower()
        if scheme in WEB_SCHEMES and web_url is None:
            web_url = uri
        elif scheme == "mailto" and mailto is None:
            mailto = parse_mailto(uri)
    one_click = (post_header or "").strip().lower() == ONE_CLICK_VALUE
    return UnsubscribeOptions(web_url, mailto, one_click)


def is_public_host(host: str) -> bool:
    """
    Check that a host resolves to public addresses only (no LAN, loopback, metadata)

    Args:
        host (str): host name or address
    Returns:
        bool: True when every resolved address is global
    """
    try:
        infos = socket.getaddrinfo(host, None)
    except (socket.gaierror, UnicodeError):
        return False
    addresses = {info[4][0] for info in infos}
    return bool(addresses) and all(
        ipaddress.ip_address(address).is_global for address in addresses
    )


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse redirects: a redirect target is not checked against private hosts."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: object,
        code: int,
        msg: str,
        headers: object,
        newurl: str,
    ) -> None:
        """
        Stop at the first response instead of following a redirect

        Args:
            req (urllib.request.Request): request
            fp (object): response body
            code (int): status
            msg (str): reason
            headers (object): response headers
            newurl (str): redirect target
        Returns:
            None: never follow
        """


def post_one_click(url: str) -> None:
    """
    Send the RFC 8058 one-click POST to a public HTTPS endpoint

    Args:
        url (str): unsubscribe URL
    Raises:
        UnsubscribeFailedError: when the URL is not public HTTPS or the server refuses
    """
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname:
        raise UnsubscribeFailedError("One-click unsubscribe needs an HTTPS link.")
    if not is_public_host(parts.hostname):
        raise UnsubscribeFailedError(f"Refused private host {parts.hostname}.")
    request = urllib.request.Request(
        url,
        data=ONE_CLICK_BODY,
        method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    opener = urllib.request.build_opener(NoRedirect)
    try:
        with opener.open(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            status = int(response.status)
    except urllib.error.HTTPError as error:
        status = error.code
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise UnsubscribeFailedError(f"List server unreachable: {error}") from error
    if status >= HTTP_ERROR_MIN:
        raise UnsubscribeFailedError(f"List server answered HTTP {status}.")


def _options_of(message_id: str) -> tuple[str, UnsubscribeOptions]:
    """
    Fetch a message's headers from its server and read its unsubscribe options

    Args:
        message_id (str): message id
    Returns:
        tuple[str, UnsubscribeOptions]: account id and options
    Raises:
        NotFoundError: when the message does not exist
        MailServerError: when the server fails
    """
    with store.session_scope() as session:
        account_id = store.get_message(session, message_id).account_id
    message = parse_raw_message(service.fetch_raw(message_id))
    header = message.get("List-Unsubscribe")
    post_header = message.get("List-Unsubscribe-Post")
    options = parse_options(
        str(header) if header is not None else None,
        str(post_header) if post_header is not None else None,
    )
    return account_id, options


def unsubscribe(message_id: str, poster: Poster = post_one_click) -> UnsubscribeResult:
    """
    Unsubscribe from a message's list: one-click POST, else mail, else link to open

    Args:
        message_id (str): message id
        poster (Poster): sends the one-click POST
    Returns:
        UnsubscribeResult: method used (and the URL to open for "link")
    Raises:
        NotFoundError: when the message does not exist
        MailServerError: when the mail server fails
        NoUnsubscribeError: when the message has no usable unsubscribe header
        UnsubscribeFailedError: when the one-click POST fails
    """
    account_id, options = _options_of(message_id)
    if options.one_click and options.web_url is not None:
        poster(options.web_url)
        return UnsubscribeResult("one_click")
    if options.mailto is not None:
        target = options.mailto
        outbox.enqueue(
            service.SendRequest(
                account_id, [target.address], [], target.subject, target.body
            )
        )
        return UnsubscribeResult("mailto")
    if options.web_url is not None:
        return UnsubscribeResult("link", options.web_url)
    raise NoUnsubscribeError("No unsubscribe link in this mail.")
