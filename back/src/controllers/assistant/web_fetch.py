"""Fetch public web pages: http(s) only, no private addresses, bounded size and time."""

import ipaddress
import socket
import urllib.error
import urllib.request
from dataclasses import dataclass
from http.client import HTTPMessage
from typing import IO
from urllib.parse import urlsplit

from controllers.assistant.registry import ToolError

ALLOWED_SCHEMES = frozenset({"http", "https"})
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
ACCEPT = "text/html,application/xhtml+xml,application/pdf,text/plain;q=0.9,*/*;q=0.8"
FETCH_TIMEOUT_SECONDS = 15.0
MAX_BODY_BYTES = 5 * 1024 * 1024
DEFAULT_CHARSET = "utf-8"


@dataclass(frozen=True)
class FetchedPage:
    """Raw answer of a web server."""

    url: str
    content_type: str
    charset: str
    body: bytes

    def text(self) -> str:
        """
        Decode the body with the announced charset

        Returns:
            str: body text (undecodable bytes replaced)
        """
        try:
            return self.body.decode(self.charset, errors="replace")
        except LookupError:
            return self.body.decode(DEFAULT_CHARSET, errors="replace")


def is_public_address(address: str) -> bool:
    """
    Tell whether an IP address is reachable on the public internet

    Args:
        address (str): IPv4 or IPv6 address
    Returns:
        bool: False for loopback, private, link-local, reserved and multicast addresses
    """
    ip = ipaddress.ip_address(address.split("%", 1)[0])
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


def check_public_url(url: str) -> None:
    """
    Refuse URLs that are not http(s) or that point to the local machine or network

    Args:
        url (str): URL to fetch
    Returns:
        None
    Raises:
        ToolError: when the scheme, host or resolved address is not allowed
    """
    parts = urlsplit(url)
    if parts.scheme.lower() not in ALLOWED_SCHEMES or not parts.hostname:
        raise ToolError(f"Only http(s) URLs can be read, got '{url}'.")
    try:
        infos = socket.getaddrinfo(parts.hostname, parts.port or None, proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError) as error:
        raise ToolError(f"Cannot resolve host '{parts.hostname}'.") from error
    if not all(is_public_address(str(info[4][0])) for info in infos):
        raise ToolError(f"'{parts.hostname}' is a local or private address; only public sites can be read.")


class PublicRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Follow redirects only to public http(s) URLs."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: HTTPMessage,
        newurl: str,
    ) -> urllib.request.Request | None:
        """
        Check the redirect target before following it

        Args:
            req (urllib.request.Request): original request
            fp (IO[bytes]): response body
            code (int): HTTP status
            msg (str): HTTP reason
            headers (HTTPMessage): response headers
            newurl (str): redirect target
        Returns:
            Optional[urllib.request.Request]: request to the target
        Raises:
            ToolError: when the target is not a public http(s) URL
        """
        check_public_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


OPENER = urllib.request.build_opener(PublicRedirectHandler)


def fetch(url: str, data: bytes | None = None, trusted: bool = False) -> FetchedPage:
    """
    Download a public URL (GET, or POST when data is given), keeping at most MAX_BODY_BYTES

    Args:
        url (str): http(s) URL
        data (Optional[bytes]): url-encoded form body for a POST
        trusted (bool): URL set by the app (an internal service), exempt from the public address check
    Returns:
        FetchedPage: final URL, content type, charset and body
    Raises:
        ToolError: when the URL is refused, unreachable or answers with an HTTP error
    """
    if not trusted:
        check_public_url(url)
    request = urllib.request.Request(url, data=data, headers={"User-Agent": USER_AGENT, "Accept": ACCEPT})
    try:
        with OPENER.open(request, timeout=FETCH_TIMEOUT_SECONDS) as response:
            body = response.read(MAX_BODY_BYTES)
            headers = response.headers
            return FetchedPage(
                url=response.geturl(),
                content_type=headers.get_content_type(),
                charset=headers.get_content_charset() or DEFAULT_CHARSET,
                body=body,
            )
    except urllib.error.HTTPError as error:
        raise ToolError(f"{url} answered HTTP {error.code} {error.reason}.") from error
    except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
        raise ToolError(f"Cannot reach {url}: {getattr(error, 'reason', error)}.") from error
