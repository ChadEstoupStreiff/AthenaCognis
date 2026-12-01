"""Recognize mailing lists among recipients, from stored list headers and list-like names."""

import json
import re
from dataclasses import dataclass
from email.utils import getaddresses
from typing import Literal

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from db import MailMessage

# Stored messages scanned for list headers per check (latest first).
SCANNED_MESSAGES = 500
MAX_CHECKED_ADDRESSES = 200
# JSON key prefix of stored list headers ("list-id", "list-post"...).
LIST_HEADER_MARK = '%"list-%'
MAILING_LIST_HEADER_MARK = '%"mailing-list"%'
LIST_POST_MAILTO = re.compile(r"<mailto:([^>?\s]+)", re.IGNORECASE)
LIST_ID_TOKEN = re.compile(r"<([^<>\s]+)>")
MAILING_LIST_ADDRESS = re.compile(r"\blist\s+([^\s;,<>]+@[^\s;,<>]+)", re.IGNORECASE)
NAME_QUOTES = "\"' "
# Local parts naming a list (English and French): all@, tous@, diffusion@, foo-l@...
LIST_LOCAL_PART = re.compile(
    r"^(all|tous|toutes|everyone|everybody|staff|list|lists|liste|listes|diffusion|"
    r"members|membres|announce|annonces?|personnel)([+._-]|$)"
    r"|[._-](l|list|liste|all|tous|diffusion)$",
    re.IGNORECASE,
)

Reason = Literal["list-post", "list-id", "mailing-list", "name"]
JsonDict = dict[str, object]


@dataclass(frozen=True)
class MailingList:
    """Recipient recognized as a mailing list, with why."""

    email: str
    name: str
    reason: Reason

    def view(self) -> JsonDict:
        """
        Serialize for the API

        Returns:
            JsonDict: email, list name and reason
        """
        return {"email": self.email, "name": self.name, "reason": self.reason}


def normalize_addresses(values: list[str]) -> list[str]:
    """
    Extract lowercase addresses ("Name <a@b>" accepted), deduplicated, in order

    Args:
        values (list[str]): recipient values
    Returns:
        list[str]: addresses
    """
    seen: dict[str, None] = {}
    for _, address in getaddresses(values):
        email = address.strip().lower()
        if "@" in email:
            seen.setdefault(email, None)
    return list(seen)[:MAX_CHECKED_ADDRESSES]


def list_id_of(email: str) -> str:
    """
    Build the List-Id identifier lists usually derive from their address

    Args:
        email (str): list address (local@domain)
    Returns:
        str: identifier (local.domain)
    """
    local_part, _, domain = email.partition("@")
    return f"{local_part}.{domain}"


def list_name(list_id: str) -> str:
    """
    Read the display name of a List-Id header ('"Team" <team.x.org>' → Team)

    Args:
        list_id (str): List-Id value
    Returns:
        str: name, "" when absent
    """
    return list_id.split("<", 1)[0].strip(NAME_QUOTES)


def lists_in_headers(headers: dict[str, str]) -> dict[str, MailingList]:
    """
    Collect list addresses one message's headers announce

    Args:
        headers (dict[str, str]): lowercase header name → value
    Returns:
        dict[str, MailingList]: by address or List-Id identifier (lowercase)
    """
    name = list_name(headers.get("list-id", ""))
    found: dict[str, MailingList] = {}
    for match in LIST_ID_TOKEN.finditer(headers.get("list-id", "")):
        token = match.group(1).lower()
        found[token] = MailingList(token, name, "list-id")
    for match in MAILING_LIST_ADDRESS.finditer(headers.get("mailing-list", "")):
        email = match.group(1).lower()
        found[email] = MailingList(email, name, "mailing-list")
    for match in LIST_POST_MAILTO.finditer(headers.get("list-post", "")):
        email = match.group(1).lower()
        found[email] = MailingList(email, name, "list-post")
    return found


def stored_list_headers(session: Session, emails: list[str]) -> list[dict[str, str]]:
    """
    Load the headers of recent list messages mentioning any of the addresses

    Args:
        session (Session): database session
        emails (list[str]): lowercase addresses
    Returns:
        list[dict[str, str]]: headers of each message, latest first
    """
    mentions = [
        MailMessage.headers.ilike(f"%{needle}%")
        for email in emails
        for needle in (email, list_id_of(email))
    ]
    query = (
        select(MailMessage.headers)
        .where(
            MailMessage.headers.is_not(None),
            or_(
                MailMessage.headers.like(LIST_HEADER_MARK),
                MailMessage.headers.like(MAILING_LIST_HEADER_MARK),
            ),
            or_(*mentions),
        )
        .order_by(MailMessage.date.desc())
        .limit(SCANNED_MESSAGES)
    )
    return [parse_headers(raw) for raw in session.scalars(query) if raw]


def parse_headers(raw: str) -> dict[str, str]:
    """
    Decode stored headers, ignoring malformed rows

    Args:
        raw (str): JSON object
    Returns:
        dict[str, str]: headers, empty when unreadable
    """
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    if not isinstance(value, dict):
        return {}
    return {str(key): str(item) for key, item in value.items()}


def known_lists(session: Session, emails: list[str]) -> dict[str, MailingList]:
    """
    Gather list addresses seen in stored mail headers for these addresses

    Args:
        session (Session): database session
        emails (list[str]): lowercase addresses
    Returns:
        dict[str, MailingList]: by address or List-Id identifier
    """
    found: dict[str, MailingList] = {}
    for headers in reversed(stored_list_headers(session, emails)):
        found.update(lists_in_headers(headers))
    return found


def match_list(email: str, known: dict[str, MailingList]) -> MailingList | None:
    """
    Recognize one address as a list (headers first, then its name)

    Args:
        email (str): lowercase address
        known (dict[str, MailingList]): lists seen in stored headers
    Returns:
        MailingList | None: list, None when it looks like a person
    """
    by_address = known.get(email)
    if by_address is not None:
        return by_address
    by_list_id = known.get(list_id_of(email))
    if by_list_id is not None:
        return MailingList(email, by_list_id.name, "list-id")
    if LIST_LOCAL_PART.search(email.partition("@")[0]):
        return MailingList(email, "", "name")
    return None


def detect_mailing_lists(session: Session, recipients: list[str]) -> list[MailingList]:
    """
    Find the recipients that are mailing lists

    Args:
        session (Session): database session
        recipients (list[str]): To, Cc and Bcc values
    Returns:
        list[MailingList]: lists, in recipient order
    """
    emails = normalize_addresses(recipients)
    if not emails:
        return []
    known = known_lists(session, emails)
    matches = (match_list(email, known) for email in emails)
    return [found for found in matches if found is not None]
