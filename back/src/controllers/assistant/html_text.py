"""Turn HTML into readable text: title, main content, and optionally the links."""

import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

SKIPPED_TAGS = frozenset(
    {"script", "style", "noscript", "svg", "template", "iframe", "nav", "footer", "aside", "form", "button", "select"}
)
SKIPPED_ROLES = frozenset({"navigation", "search", "banner", "contentinfo", "menu", "menubar", "dialog"})
BOILERPLATE_WORDS = "nav|navbar|navbox|menu|sidebar|dropdown|breadcrumb|breadcrumbs|cookie|cookies|consent|toc|share|social|related|newsletter|popup|modal|advert|ads"
# A class or id token starting or ending with a boilerplate word: "vector-dropdown", "nav-links", "toc".
BOILERPLATE_TOKEN = re.compile(rf"^(?:{BOILERPLATE_WORDS})(?:[-_].*)?$|^.*[-_](?:{BOILERPLATE_WORDS})$", re.IGNORECASE)
NEVER_SKIPPED_TAGS = frozenset({"html", "body", "main", "article"})
MAIN_TAGS = frozenset({"main", "article"})
MAIN_ROLE = "main"
VOID_TAGS = frozenset(
    {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
)
BLOCK_TAGS = frozenset(
    {
        "p", "div", "section", "article", "main", "header", "br", "hr", "li", "ul", "ol", "table", "tr",
        "h1", "h2", "h3", "h4", "h5", "h6", "pre", "blockquote", "dd", "dt", "figcaption", "summary",
    }
)
LINE_PREFIX = {"h1": "# ", "h2": "## ", "h3": "### ", "h4": "#### ", "h5": "##### ", "h6": "###### ", "li": "- "}
CELL_TAGS = frozenset({"td", "th"})
CELL_SEPARATOR = " | "
LINK_SCHEMES = frozenset({"http", "https"})
MIN_MAIN_CHARS = 200
INLINE_SPACES = re.compile(r"[ \t\r\f\v ]+")
MARKER_ONLY_LINE = re.compile(r"^[#\-|\s]*$")
BLANK_LINES = re.compile(r"\n{3,}")


@dataclass(frozen=True)
class PageLink:
    """One link of a page."""

    text: str
    url: str


@dataclass
class PageText:
    """Readable content of an HTML page."""

    title: str
    text: str
    links: list[PageLink] = field(default_factory=list)


@dataclass(frozen=True)
class OpenElement:
    """An element being read, with what it inherits from its parents."""

    tag: str
    skipped: bool
    in_main: bool


def is_skipped(tag: str, attrs: dict[str, str | None]) -> bool:
    """
    Tell whether an element holds boilerplate or hidden content

    Args:
        tag (str): tag name
        attrs (dict[str, Optional[str]]): tag attributes
    Returns:
        bool: True for scripts, navigation, menus, hidden parts and similar
    """
    hidden = "hidden" in attrs or attrs.get("aria-hidden") == "true"
    if tag in NEVER_SKIPPED_TAGS:
        return False
    tokens = f"{attrs.get('class') or ''} {attrs.get('id') or ''}".split()
    boilerplate = any(BOILERPLATE_TOKEN.match(token) for token in tokens)
    return tag in SKIPPED_TAGS or attrs.get("role") in SKIPPED_ROLES or hidden or boilerplate


class ReadableTextParser(HTMLParser):
    """Collect visible text (whole page and main content), the title and the links of an HTML document."""

    def __init__(self, base_url: str) -> None:
        """
        Start an empty parse

        Args:
            base_url (str): page URL, to make links absolute
        Returns:
            None
        """
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.stack: list[OpenElement] = []
        self.parts: list[str] = []
        self.main_parts: list[str] = []
        self.title_parts: list[str] = []
        self.links: list[PageLink] = []
        self.pending_prefix = ""
        self.link_href: str | None = None
        self.link_parts: list[str] = []

    @property
    def current(self) -> OpenElement:
        """
        Innermost open element (a neutral root when none)

        Returns:
            OpenElement: element
        """
        return self.stack[-1] if self.stack else OpenElement("", False, False)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """
        Open an element, then start lines, cells and links

        Args:
            tag (str): tag name
            attrs (list[tuple[str, Optional[str]]]): tag attributes
        Returns:
            None
        """
        values = dict(attrs)
        parent = self.current
        element = OpenElement(
            tag,
            parent.skipped or is_skipped(tag, values),
            parent.in_main or tag in MAIN_TAGS or values.get("role") == MAIN_ROLE,
        )
        if tag not in VOID_TAGS:
            self.stack.append(element)
        if element.skipped:
            return
        if tag in BLOCK_TAGS:
            self.emit("\n", element)
            self.pending_prefix = LINE_PREFIX.get(tag, "")
        elif tag in CELL_TAGS:
            self.emit(CELL_SEPARATOR, element)
        elif tag == "a":
            self.link_href, self.link_parts = values.get("href"), []

    def handle_endtag(self, tag: str) -> None:
        """
        Close an element (and any unclosed children), ending its line or link

        Args:
            tag (str): tag name
        Returns:
            None
        """
        if all(element.tag != tag for element in self.stack):
            return
        while self.stack and self.stack[-1].tag != tag:
            self.stack.pop()
        closed = self.stack.pop()
        if closed.skipped:
            return
        if tag in BLOCK_TAGS:
            self.pending_prefix = ""
            self.emit("" if tag == "li" else "\n", closed)
        elif tag == "a":
            self.close_link()

    def handle_data(self, data: str) -> None:
        """
        Keep visible text, opening the pending line prefix (heading or list marker) before it

        Args:
            data (str): text between tags
        Returns:
            None
        """
        element = self.current
        if element.skipped:
            return
        if element.tag == "title":
            self.title_parts.append(data)
            return
        if data.strip() and self.pending_prefix:
            data, self.pending_prefix = self.pending_prefix + data.lstrip(), ""
        self.emit(data, element)
        if self.link_href is not None:
            self.link_parts.append(data)

    def emit(self, text: str, element: OpenElement) -> None:
        """
        Add text to the page, and to the main content when inside it

        Args:
            text (str): text or line break
            element (OpenElement): element the text belongs to
        Returns:
            None
        """
        self.parts.append(text)
        if element.in_main:
            self.main_parts.append(text)

    def readable_text(self) -> str:
        """
        Pick the main content when the page marks one, else the whole page

        Returns:
            str: tidy text
        """
        main_text = tidy("".join(self.main_parts))
        return main_text if len(main_text) >= MIN_MAIN_CHARS else tidy("".join(self.parts))

    def close_link(self) -> None:
        """
        Record the link being read when it points to a web page

        Returns:
            None
        """
        href, self.link_href = self.link_href, None
        text = " ".join("".join(self.link_parts).split())
        if not href or not text:
            return
        url = urljoin(self.base_url, href)
        if urlsplit(url).scheme in LINK_SCHEMES:
            self.links.append(PageLink(text, url))


def tidy(text: str) -> str:
    """
    Collapse spaces, drop lines holding only list, heading or cell markers, collapse blank lines

    Args:
        text (str): raw text
    Returns:
        str: tidy text
    """
    lines = [INLINE_SPACES.sub(" ", line).strip() for line in text.split("\n")]
    kept = ["" if MARKER_ONLY_LINE.match(line) else line for line in lines]
    return BLANK_LINES.sub("\n\n", "\n".join(kept)).strip()


def html_to_text(html: str, base_url: str) -> PageText:
    """
    Extract the readable content of an HTML page

    Args:
        html (str): HTML source
        base_url (str): page URL, to make links absolute
    Returns:
        PageText: title, text and links
    """
    parser = ReadableTextParser(base_url)
    parser.feed(html)
    parser.close()
    unique_links = list({link.url: link for link in parser.links}.values())
    return PageText(tidy("".join(parser.title_parts)), parser.readable_text(), unique_links)
