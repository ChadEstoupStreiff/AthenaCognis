"""Tools of the live paper search: OpenAlex and arXiv search, the web, and proposing a paper."""

from dataclasses import replace
from typing import Dict, List, Optional
from urllib.parse import urlencode
from xml.etree import ElementTree

from controllers.assistant.activity_tools import ACTIVITY_TOOLS
from controllers.assistant.registry import (
    Tool,
    ToolArgs,
    ToolError,
    ToolHandler,
    ToolParam,
    always_taints,
    serialize,
)
from controllers.assistant.web_fetch import fetch
from controllers.assistant.web_tools import WEB_TOOLS
from controllers.paper_agent.state import Proposal, SearchRun

ARXIV_URL = "https://export.arxiv.org/api/query"
ATOM = "{http://www.w3.org/2005/Atom}"
DEFAULT_ARXIV_LIMIT = 8
MAX_ARXIV_LIMIT = 25
MAX_AUTHORS = 6
ABSTRACT_CHARS = 600
MAX_PROPOSAL_ABSTRACT_CHARS = 1500
MAX_REASON_CHARS = 500
MIN_RELEVANCE = 1
MAX_RELEVANCE = 5
DETAIL_CHARS = 160
SHARED_TOOL_NAMES = ("search_papers", "web_search", "read_web_page")
SEARCH_TOOL_NAMES = frozenset({"search_papers", "search_arxiv", "web_search"})
WEB_TOOL_NAMES = frozenset({"web_search", "read_web_page"})
SOURCE_LABELS = {
    "search_papers": "OpenAlex",
    "search_arxiv": "arXiv",
    "web_search": "web",
    "read_web_page": "web",
}

JsonRow = Dict[str, object]


def element_text(entry: ElementTree.Element, tag: str) -> str:
    """
    Single-spaced text of a child of an Atom entry

    Args:
        entry (ElementTree.Element): entry
        tag (str): child tag, without namespace
    Returns:
        str: text, empty when missing
    """
    return " ".join((entry.findtext(f"{ATOM}{tag}") or "").split())


def pdf_link(entry: ElementTree.Element) -> str:
    """
    PDF link of an arXiv entry

    Args:
        entry (ElementTree.Element): entry
    Returns:
        str: PDF URL, empty when none
    """
    for link in entry.findall(f"{ATOM}link"):
        if link.get("title") == "pdf":
            return link.get("href", "")
    return ""


def arxiv_row(entry: ElementTree.Element) -> JsonRow:
    """
    Describe one arXiv entry

    Args:
        entry (ElementTree.Element): Atom entry
    Returns:
        JsonRow: title, authors, year, links, abstract
    """
    names = [element_text(author, "name") for author in entry.findall(f"{ATOM}author")]
    return {
        "title": element_text(entry, "title"),
        "authors": names[:MAX_AUTHORS] + (["et al."] if len(names) > MAX_AUTHORS else []),
        "year": element_text(entry, "published")[:4],
        "url": element_text(entry, "id"),
        "pdf": pdf_link(entry),
        "abstract": element_text(entry, "summary")[:ABSTRACT_CHARS],
    }


def parse_arxiv_feed(payload: str) -> List[JsonRow]:
    """
    Read the entries of an arXiv Atom feed

    Args:
        payload (str): Atom XML
    Returns:
        List[JsonRow]: papers
    Raises:
        ToolError: when the feed is not XML
    """
    try:
        root = ElementTree.fromstring(payload)
    except ElementTree.ParseError as error:
        raise ToolError("arXiv answered with something else than an Atom feed.") from error
    return [arxiv_row(entry) for entry in root.findall(f"{ATOM}entry") if element_text(entry, "title")]


def search_arxiv(args: ToolArgs) -> List[JsonRow]:
    """
    Search arXiv preprints

    Args:
        args (ToolArgs): query, limit, sort
    Returns:
        List[JsonRow]: papers, best first
    """
    limit = min(MAX_ARXIV_LIMIT, max(1, args.integer("limit", DEFAULT_ARXIV_LIMIT)))
    sort = "submittedDate" if args.text("sort") == "newest" else "relevance"
    params = {
        "search_query": f"all:{args.required_text('query')}",
        "max_results": limit,
        "sortBy": sort,
        "sortOrder": "descending",
    }
    return parse_arxiv_feed(fetch(f"{ARXIV_URL}?{urlencode(params)}").text())


SEARCH_ARXIV = Tool(
    "search_arxiv",
    "Search arXiv preprints: title, authors, year, arXiv URL, PDF and abstract. Best for recent work in "
    "computer science, physics, mathematics and quantitative biology.",
    search_arxiv,
    (
        ToolParam("query", "string", "topic words; AND/OR/ANDNOT and \"quoted phrases\" work", required=True),
        ToolParam("limit", "integer", f"maximum papers (default {DEFAULT_ARXIV_LIMIT})"),
        ToolParam("sort", "string", "relevance (default) or newest"),
    ),
    group="internet",
    taints=always_taints,
)


def clamp_relevance(value: Optional[float]) -> int:
    """
    Bring a relevance score into 1..5 (0 when not given)

    Args:
        value (Optional[float]): score
    Returns:
        int: score
    """
    if value is None:
        return 0
    return min(MAX_RELEVANCE, max(MIN_RELEVANCE, round(value)))


def read_proposal(args: ToolArgs) -> Proposal:
    """
    Build a proposal from the tool arguments

    Args:
        args (ToolArgs): propose_paper arguments
    Returns:
        Proposal: paper (id 0, numbered when added)
    """
    return Proposal(
        id=0,
        title=args.required_text("title"),
        reason=args.required_text("reason")[:MAX_REASON_CHARS],
        authors=args.text("authors") or "",
        year=(args.text("year") or "")[:4],
        venue=args.text("venue") or "",
        doi=args.text("doi") or "",
        url=args.text("url") or "",
        pdf_url=args.text("pdf_url") or "",
        abstract=(args.text("abstract") or "")[:MAX_PROPOSAL_ABSTRACT_CHARS],
        relevance=clamp_relevance(args.number("relevance")),
        found_with=args.text("found_with") or "",
    )


def propose_handler(run: SearchRun) -> ToolHandler:
    """
    Build the propose_paper handler of one run

    Args:
        run (SearchRun): run receiving the proposals
    Returns:
        ToolHandler: handler
    """

    def propose(args: ToolArgs) -> str:
        """
        Add a paper to the proposals, after checking it was found and is new

        Args:
            args (ToolArgs): paper fields
        Returns:
            str: confirmation
        Raises:
            ToolError: when the paper was not found by a tool, or is known
        """
        proposal = read_proposal(args)
        if not run.was_seen(proposal.title, proposal.doi, proposal.url):
            raise ToolError("This paper was not in any search result or page read: propose only papers you found.")
        known = run.is_known(proposal.title, proposal.doi)
        if known is not None:
            raise ToolError(f"Not added: {known}. Look for other papers.")
        count = run.propose(proposal)
        return f"Proposed (#{count}). Keep searching for other relevant papers."

    return propose


def propose_tool(run: SearchRun) -> Tool:
    """
    propose_paper tool of one run

    Args:
        run (SearchRun): run receiving the proposals
    Returns:
        Tool: tool
    """
    return Tool(
        "propose_paper",
        "Show a relevant paper to the user right away. Call it as soon as you are confident a paper you found "
        "matches the request; copy its fields from the search result or page.",
        propose_handler(run),
        (
            ToolParam("title", "string", "exact title as found", required=True),
            ToolParam("reason", "string", "one or two sentences: why it matches the request", required=True),
            ToolParam("authors", "string", "authors, comma-separated"),
            ToolParam("year", "string", "publication year"),
            ToolParam("venue", "string", "journal, conference or repository"),
            ToolParam("doi", "string", "DOI, when known"),
            ToolParam("url", "string", "landing page URL (arXiv, publisher, DOI link)"),
            ToolParam("pdf_url", "string", "open PDF URL, when known"),
            ToolParam("abstract", "string", "abstract, when known"),
            ToolParam("relevance", "integer", "1 (loosely related) to 5 (exactly what is asked)"),
            ToolParam("found_with", "string", "openalex, arxiv or web"),
        ),
        group="activity",
    )


def call_detail(args: ToolArgs) -> str:
    """
    Short description of what a call looks for

    Args:
        args (ToolArgs): call arguments
    Returns:
        str: query, URL or title
    """
    for name in ("query", "url", "title"):
        value = args.text(name)
        if value:
            return value[:DETAIL_CHARS]
    return ""


def outcome_text(name: str, value: object) -> str:
    """
    Short outcome of a successful call

    Args:
        name (str): tool name
        value (object): handler result
    Returns:
        str: e.g. "8 results on arXiv"
    """
    if isinstance(value, list):
        return f"{len(value)} result(s) on {SOURCE_LABELS.get(name, name)}"
    if name == "read_web_page":
        return "page read"
    return str(value)


def recorded(tool: Tool, run: SearchRun) -> Tool:
    """
    Wrap a tool so each call shows in the run's steps and its output is remembered

    Args:
        tool (Tool): tool
        run (SearchRun): run
    Returns:
        Tool: wrapped tool
    """
    handler = tool.handler

    def record(args: ToolArgs) -> object:
        """
        Run the call, recording its start and end

        Args:
            args (ToolArgs): call arguments
        Returns:
            object: handler result
        Raises:
            ToolError: re-raised from the handler
        """
        step = run.start_tool(tool.name, call_detail(args))
        try:
            value = handler(args)
        except (ToolError, OSError, ValueError, LookupError, RuntimeError) as error:
            run.end_tool(step, False, str(error))
            raise
        run.end_tool(step, True, outcome_text(tool.name, value))
        if tool.name != "propose_paper":
            run.remember(serialize(value))
        return value

    return replace(tool, handler=record)


def shared_tools() -> List[Tool]:
    """
    App tools the search reuses (OpenAlex search, web search, page reading)

    Returns:
        List[Tool]: tools
    """
    by_name = {tool.name: tool for tool in (*ACTIVITY_TOOLS, *WEB_TOOLS)}
    return [by_name[name] for name in SHARED_TOOL_NAMES]


def search_tools(run: SearchRun, use_web: bool) -> Dict[str, Tool]:
    """
    Tools of one run, recorded in its steps

    Args:
        run (SearchRun): run
        use_web (bool): allow web search and page reading
    Returns:
        Dict[str, Tool]: tools by name
    """
    tools = [*shared_tools(), SEARCH_ARXIV, propose_tool(run)]
    if not use_web:
        tools = [tool for tool in tools if tool.name not in WEB_TOOL_NAMES]
    return {tool.name: recorded(tool, run) for tool in tools}
