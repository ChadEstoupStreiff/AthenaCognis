"""Internet tools: search the web (self-hosted SearXNG) and read web pages."""

import json
import os
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from urllib.parse import urlencode

from controllers.assistant.html_text import PageText, html_to_text
from controllers.assistant.registry import Tool, ToolArgs, ToolError, ToolParam, always_taints
from controllers.assistant.web_fetch import FetchedPage, fetch

# SearXNG service of docker-compose.yml (JSON output enabled in config/searxng/settings.yml).
SEARXNG_URL = os.environ.get("SEARXNG_URL", "http://searxng:8080").rstrip("/")
SEARCH_PATH = "/search"
DEFAULT_SEARCH_LIMIT = 8
MAX_SEARCH_LIMIT = 20
PAGE_CHUNK_CHARS = 6500
DEFAULT_LINK_LIMIT = 40
PAGE_CACHE_SIZE = 16
PAGE_CACHE_SECONDS = 600.0
HTML_TYPES = frozenset({"text/html", "application/xhtml+xml"})
TEXT_TYPES = frozenset({"application/json", "application/xml", "application/javascript"})
PDF_TYPE = "application/pdf"

JsonRow = dict[str, object]


@dataclass(frozen=True)
class SearchResult:
    """One web search hit."""

    title: str
    url: str
    snippet: str


def search_url(query: str) -> str:
    """
    Build the SearXNG JSON search URL

    Args:
        query (str): search words
    Returns:
        str: URL
    """
    return f"{SEARXNG_URL}{SEARCH_PATH}?{urlencode({'q': query, 'format': 'json'})}"


def parse_search_results(payload: str) -> list[SearchResult]:
    """
    Read the results of a SearXNG JSON answer

    Args:
        payload (str): JSON answer
    Returns:
        list[SearchResult]: results with a URL and a title, best first
    Raises:
        ToolError: when the answer is not SearXNG JSON
    """
    try:
        data = json.loads(payload)
    except json.JSONDecodeError as error:
        raise ToolError("The search service did not answer JSON; enable the json format in SearXNG.") from error
    rows = data.get("results") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise ToolError("The search service answered without results.")
    hits = [row for row in rows if isinstance(row, dict) and row.get("url") and row.get("title")]
    return [SearchResult(str(row["title"]), str(row["url"]), str(row.get("content") or "")) for row in hits]


def web_search(args: ToolArgs) -> list[JsonRow]:
    """
    Search the web and return titles, URLs and snippets

    Args:
        args (ToolArgs): query, limit
    Returns:
        list[JsonRow]: results, best first
    Raises:
        ToolError: when the search service is unreachable or answers badly
    """
    query = args.required_text("query")
    limit = min(MAX_SEARCH_LIMIT, max(1, args.integer("limit", DEFAULT_SEARCH_LIMIT)))
    try:
        page = fetch(search_url(query), trusted=True)
    except ToolError as error:
        raise ToolError(f"Web search is unavailable ({error}) Is the searxng container running?") from error
    results = parse_search_results(page.text())
    return [{"title": hit.title, "url": hit.url, "snippet": hit.snippet} for hit in results[:limit]]


class PageCache:
    """Recently read pages, so reading further into a page does not download it again."""

    def __init__(self, size: int = PAGE_CACHE_SIZE, ttl: float = PAGE_CACHE_SECONDS) -> None:
        """
        Create an empty cache

        Args:
            size (int): pages kept
            ttl (float): seconds a page stays valid
        Returns:
            None
        """
        self._size = size
        self._ttl = ttl
        self._lock = threading.Lock()
        self._pages: OrderedDict[str, tuple[float, PageText, str]] = OrderedDict()

    def get(self, url: str) -> tuple[PageText, str] | None:
        """
        Return a cached page if still fresh

        Args:
            url (str): asked URL
        Returns:
            Optional[tuple[PageText, str]]: page content and final URL
        """
        with self._lock:
            entry = self._pages.get(url)
            if entry is None or time.monotonic() - entry[0] > self._ttl:
                return None
            self._pages.move_to_end(url)
            return entry[1], entry[2]

    def put(self, url: str, page: PageText, final_url: str) -> None:
        """
        Store a page, dropping the oldest beyond the size

        Args:
            url (str): asked URL
            page (PageText): page content
            final_url (str): URL after redirects
        Returns:
            None
        """
        with self._lock:
            self._pages[url] = (time.monotonic(), page, final_url)
            self._pages.move_to_end(url)
            while len(self._pages) > self._size:
                self._pages.popitem(last=False)


PAGE_CACHE = PageCache()


def pdf_text(body: bytes) -> str:
    """
    Extract the text of a PDF document

    Args:
        body (bytes): PDF bytes
    Returns:
        str: text of every page
    Raises:
        ToolError: when the PDF cannot be opened
    """
    import fitz

    try:
        with fitz.open(stream=body, filetype="pdf") as document:
            return "\n\n".join(page.get_text() for page in document)
    except (RuntimeError, ValueError) as error:
        raise ToolError(f"Cannot read this PDF: {error}.") from error


def page_content(page: FetchedPage) -> PageText:
    """
    Turn a downloaded page into readable text according to its type

    Args:
        page (FetchedPage): downloaded page
    Returns:
        PageText: title, text and links
    Raises:
        ToolError: when the content type cannot be read as text
    """
    if page.content_type in HTML_TYPES:
        return html_to_text(page.text(), page.url)
    if page.content_type == PDF_TYPE:
        return PageText("", pdf_text(page.body))
    if page.content_type.startswith("text/") or page.content_type in TEXT_TYPES:
        return PageText("", page.text().strip())
    raise ToolError(f"Cannot read content of type '{page.content_type}' as text.")


def load_page(url: str) -> tuple[PageText, str]:
    """
    Read a page from the cache, or download it

    Args:
        url (str): page URL
    Returns:
        tuple[PageText, str]: page content and final URL
    """
    cached = PAGE_CACHE.get(url)
    if cached is not None:
        return cached
    fetched = fetch(url)
    content = page_content(fetched)
    PAGE_CACHE.put(url, content, fetched.url)
    return content, fetched.url


def format_page(content: PageText, final_url: str, start: int, include_links: bool) -> str:
    """
    Write one chunk of a page, with a pointer to the next one

    Args:
        content (PageText): page content
        final_url (str): URL after redirects
        start (int): first character of the chunk
        include_links (bool): append the page links
    Returns:
        str: tool result
    """
    total = len(content.text)
    end = min(total, start + PAGE_CHUNK_CHARS)
    lines = [f"URL: {final_url}"]
    if content.title:
        lines.append(f"Title: {content.title}")
    position = f"Characters {start}-{end} of {total}"
    lines.append(f"{position} (call again with start={end} for more)" if end < total else position)
    lines += ["", content.text[start:end] or "(no text)"]
    if include_links and content.links:
        lines += ["", "Links:"] + [f"- [{link.text}]({link.url})" for link in content.links[:DEFAULT_LINK_LIMIT]]
    return "\n".join(lines)


def read_web_page(args: ToolArgs) -> str:
    """
    Read the text of a web page (HTML, PDF or plain text), one chunk at a time

    Args:
        args (ToolArgs): url, start, include_links
    Returns:
        str: page chunk
    Raises:
        ToolError: when start is past the end of the page
    """
    url = args.required_text("url")
    start = max(0, args.integer("start", 0))
    content, final_url = load_page(url)
    if start and start >= len(content.text):
        raise ToolError(f"start={start} is past the end of the page ({len(content.text)} characters).")
    return format_page(content, final_url, start, args.flag("include_links"))


WEB_TOOLS = (
    Tool(
        "web_search",
        "Search the internet. Returns titles, URLs and snippets; read_web_page the best hits before relying on them.",
        web_search,
        (
            ToolParam("query", "string", "search words", required=True),
            ToolParam("limit", "integer", f"maximum results (default {DEFAULT_SEARCH_LIMIT})"),
        ),
        group="internet",
        taints=always_taints,
    ),
    Tool(
        "read_web_page",
        f"Read the text of a public web page or online PDF, {PAGE_CHUNK_CHARS} characters at a time. "
        "Cite the URLs you used in your answer.",
        read_web_page,
        (
            ToolParam("url", "string", "full http(s) URL", required=True),
            ToolParam("start", "integer", "character to start from, to read further (default 0)"),
            ToolParam("include_links", "boolean", "also list the links of the page"),
        ),
        group="internet",
        taints=always_taints,
    ),
)
