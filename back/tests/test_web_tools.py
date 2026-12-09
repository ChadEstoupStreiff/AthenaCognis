"""Internet tools: URL guard, HTML extraction, SearXNG results and page chunks."""

import socket

import pytest

from controllers.assistant import web_fetch, web_tools
from controllers.assistant.html_text import html_to_text
from controllers.assistant.registry import ToolArgs, ToolError
from controllers.assistant.web_fetch import (
    FetchedPage,
    check_public_url,
    is_public_address,
)

PUBLIC_IP = "93.184.215.14"
SEARCH_ANSWER = """{"query": "pi", "results": [
  {"url": "https://example.org/pi", "title": "Pi digits", "content": "The first digits of pi are 3.14159.", "engine": "bing"},
  {"url": "https://docs.python.org/3/", "title": "Python docs", "engine": "google"},
  {"title": "No URL"}
]}"""
ARTICLE_PAGE = """<html><head><title> Pi &amp; friends </title><style>p{color:red}</style></head>
<body><nav><a href="/menu">Menu</a></nav><h1>Pi</h1><p>Pi is   about <a href="/value">3.14</a>.</p>
<script>alert(1)</script><ul><li>One</li><li>Two</li></ul><footer>Copyright</footer></body></html>"""


def fake_resolver(address: str) -> object:
    """
    Build a getaddrinfo replacement that resolves every host to one address

    Args:
        address (str): address to return
    Returns:
        object: getaddrinfo-compatible function
    """

    def resolve(host: str, port: object, *args: object, **kwargs: object) -> list[tuple[object, ...]]:
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 0))]

    return resolve


@pytest.mark.parametrize(
    "address,expected",
    [("8.8.8.8", True), ("127.0.0.1", False), ("10.1.2.3", False), ("192.168.1.10", False), ("169.254.169.254", False),
     ("::1", False), ("::ffff:127.0.0.1", False), ("2606:4700::1111", True)],
)
def test_public_address(address: str, expected: bool) -> None:
    """
    Classify public and local addresses

    Args:
        address (str): address
        expected (bool): whether it is public
    Returns:
        None
    """
    assert is_public_address(address) is expected


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://example.org/x", "http:///nohost", "gopher://a"])
def test_check_refuses_other_schemes(url: str) -> None:
    """
    Refuse non-http(s) URLs

    Args:
        url (str): URL
    Returns:
        None
    """
    with pytest.raises(ToolError):
        check_public_url(url)


def test_check_refuses_private_hosts(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Refuse hosts resolving to the local network, accept public ones

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    monkeypatch.setattr(web_fetch.socket, "getaddrinfo", fake_resolver("172.18.0.2"))
    with pytest.raises(ToolError, match="local or private"):
        check_public_url("http://back_db:3306/")
    monkeypatch.setattr(web_fetch.socket, "getaddrinfo", fake_resolver(PUBLIC_IP))
    check_public_url("https://example.org/")


def test_html_to_text_keeps_readable_content() -> None:
    """
    Keep title, headings, paragraphs and list items; drop scripts, styles and navigation

    Returns:
        None
    """
    page = html_to_text(ARTICLE_PAGE, "https://example.org/a/")
    assert page.title == "Pi & friends"
    assert page.text == "# Pi\n\nPi is about 3.14.\n\n- One\n- Two"
    assert [link.url for link in page.links] == ["https://example.org/value"]


def test_html_to_text_prefers_main_content() -> None:
    """
    Keep only the main region when marked, without menus or hidden parts inside it

    Returns:
        None
    """
    body = "Main paragraph. " * 20
    html = (
        '<html class="skin-toc-available"><body><div class="top-links">Site links</div>'
        f'<div role="main"><div class="vector-dropdown"><ul><li>Deutsch</li></ul></div>'
        f'<p>{body}</p><p hidden>Hidden</p></div></body></html>'
    )
    page = html_to_text(html, "https://example.org/")
    assert page.text == body.strip()


def test_parse_search_results() -> None:
    """
    Keep results that have a URL and a title, with their snippet

    Returns:
        None
    """
    results = web_tools.parse_search_results(SEARCH_ANSWER)
    assert [(hit.title, hit.url) for hit in results] == [
        ("Pi digits", "https://example.org/pi"),
        ("Python docs", "https://docs.python.org/3/"),
    ]
    assert results[0].snippet == "The first digits of pi are 3.14159."
    assert results[1].snippet == ""


def test_parse_search_results_needs_json() -> None:
    """
    Explain an HTML answer (json format disabled in SearXNG)

    Returns:
        None
    """
    with pytest.raises(ToolError, match="json format"):
        web_tools.parse_search_results("<html></html>")


def test_web_search_queries_searxng(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Ask the SearXNG JSON endpoint as a trusted internal URL and cap the results

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    calls: list[tuple[str, bool]] = []

    def fake_fetch(url: str, data: bytes | None = None, trusted: bool = False) -> FetchedPage:
        calls.append((url, trusted))
        return FetchedPage(url, "application/json", "utf-8", SEARCH_ANSWER.encode())

    monkeypatch.setattr(web_tools, "fetch", fake_fetch)
    rows = web_tools.web_search(ToolArgs({"query": "pi digits", "limit": 1}))
    assert rows == [{"title": "Pi digits", "url": "https://example.org/pi", "snippet": "The first digits of pi are 3.14159."}]
    assert calls == [(f"{web_tools.SEARXNG_URL}/search?q=pi+digits&format=json", True)]


def test_web_search_explains_missing_service(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Point to the searxng container when the service is unreachable

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """

    def unreachable(url: str, data: bytes | None = None, trusted: bool = False) -> FetchedPage:
        raise ToolError(f"Cannot reach {url}: Name or service not known.")

    monkeypatch.setattr(web_tools, "fetch", unreachable)
    with pytest.raises(ToolError, match="searxng container"):
        web_tools.web_search(ToolArgs({"query": "pi"}))


def test_read_web_page_in_chunks(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Read a long page chunk by chunk, downloading it once

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    downloads: list[str] = []
    body = "x" * (web_tools.PAGE_CHUNK_CHARS + 10)

    def fake_fetch(url: str, data: bytes | None = None) -> FetchedPage:
        downloads.append(url)
        return FetchedPage(url, "text/plain", "utf-8", body.encode())

    monkeypatch.setattr(web_tools, "fetch", fake_fetch)
    monkeypatch.setattr(web_tools, "PAGE_CACHE", web_tools.PageCache())
    first = web_tools.read_web_page(ToolArgs({"url": "https://example.org/long"}))
    assert f"call again with start={web_tools.PAGE_CHUNK_CHARS}" in first
    second = web_tools.read_web_page(ToolArgs({"url": "https://example.org/long", "start": web_tools.PAGE_CHUNK_CHARS}))
    assert second.endswith("x" * 10) and "call again" not in second
    assert downloads == ["https://example.org/long"]
    with pytest.raises(ToolError, match="past the end"):
        web_tools.read_web_page(ToolArgs({"url": "https://example.org/long", "start": 10**6}))


def test_read_web_page_refuses_binary(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Refuse content that is not text, HTML or PDF

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    monkeypatch.setattr(web_tools, "fetch", lambda url, data=None: FetchedPage(url, "image/png", "utf-8", b"\x89PNG"))
    monkeypatch.setattr(web_tools, "PAGE_CACHE", web_tools.PageCache())
    with pytest.raises(ToolError, match="image/png"):
        web_tools.read_web_page(ToolArgs({"url": "https://example.org/logo.png"}))


def test_whole_file_download_refuses_oversized_bodies() -> None:
    """
    Truncate page bodies, but refuse a whole file larger than its limit
    """
    from io import BytesIO

    from controllers.assistant.web_fetch import MAX_BODY_BYTES, read_body

    assert read_body(BytesIO(b"x" * (MAX_BODY_BYTES + 10)), None) == b"x" * MAX_BODY_BYTES
    assert read_body(BytesIO(b"abc"), 3) == b"abc"
    with pytest.raises(ToolError, match="larger than"):
        read_body(BytesIO(b"abcd"), 3)
