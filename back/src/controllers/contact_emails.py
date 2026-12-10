"""Email addresses of People contacts: the primary Contact.email plus ContactEmail extras"""

from typing import Dict, List, Optional

from sqlalchemy import ColumnElement, Select, func, or_, select, union
from sqlalchemy.orm import InstrumentedAttribute, Session

from db import Contact, ContactEmail


def clean_emails(emails: List[Optional[str]]) -> List[str]:
    """
    Trim addresses and drop blanks and case-insensitive duplicates, keeping order

    Args:
        emails (List[Optional[str]]): raw addresses
    Returns:
        List[str]: cleaned addresses, first one first
    """
    seen: set[str] = set()
    cleaned: List[str] = []
    for email in emails:
        address = (email or "").strip()
        if address and address.lower() not in seen:
            seen.add(address.lower())
            cleaned.append(address)
    return cleaned


def emails_of(session: Session, contact: Contact) -> List[str]:
    """
    List every address of a contact, primary first

    Args:
        session (Session): session
        contact (Contact): contact
    Returns:
        List[str]: addresses
    """
    extras = session.scalars(
        select(ContactEmail.email)
        .where(ContactEmail.contact_id == contact.id)
        .order_by(ContactEmail.email)
    )
    return clean_emails([contact.email, *extras])


def emails_by_contact(session: Session, contacts: List[Contact]) -> Dict[str, List[str]]:
    """
    List every address of several contacts in one query, primary first

    Args:
        session (Session): session
        contacts (List[Contact]): contacts
    Returns:
        Dict[str, List[str]]: addresses by contact id
    """
    extras: Dict[str, List[Optional[str]]] = {str(contact.id): [contact.email] for contact in contacts}
    rows = session.execute(
        select(ContactEmail.contact_id, ContactEmail.email)
        .where(ContactEmail.contact_id.in_(extras))
        .order_by(ContactEmail.email)
    )
    for contact_id, email in rows:
        extras[str(contact_id)].append(email)
    return {contact_id: clean_emails(emails) for contact_id, emails in extras.items()}


def set_emails(session: Session, contact: Contact, emails: List[Optional[str]]) -> None:
    """
    Replace the addresses of a contact: first one primary, others extra

    Args:
        session (Session): session
        contact (Contact): contact (must have an id, flush first when new)
        emails (List[Optional[str]]): addresses
    """
    cleaned = clean_emails(emails)
    contact.email = cleaned[0] if cleaned else None
    session.query(ContactEmail).filter(ContactEmail.contact_id == contact.id).delete()
    session.add_all(ContactEmail(contact_id=contact.id, email=email) for email in cleaned[1:])


def address_rows() -> Select[tuple[str, str]]:
    """
    SQL rows (contact_id, lowercase email) of every contact address

    Returns:
        Select[tuple[str, str]]: union of primary and extra addresses
    """
    primary = select(Contact.id.label("contact_id"), func.lower(Contact.email).label("email")).where(
        Contact.email.isnot(None)
    )
    extra = select(ContactEmail.contact_id, func.lower(ContactEmail.email).label("email"))
    return select(union(primary, extra).subquery())


def addresses_of_contact(contact_id: str) -> Select[tuple[str]]:
    """
    SQL lowercase addresses of one contact

    Args:
        contact_id (str): contact id
    Returns:
        Select[tuple[str]]: addresses
    """
    rows = address_rows().subquery()
    return select(rows.c.email).where(rows.c.contact_id == contact_id)


def all_addresses() -> Select[tuple[str]]:
    """
    SQL lowercase addresses of every contact

    Returns:
        Select[tuple[str]]: addresses
    """
    rows = address_rows().subquery()
    return select(rows.c.email)


def contact_id_for(address: ColumnElement[str] | InstrumentedAttribute[str] | str) -> Select[tuple[str]]:
    """
    SQL id of the first contact owning an address

    Args:
        address (ColumnElement[str] | InstrumentedAttribute[str] | str): lowercase address, literal or column
    Returns:
        Select[tuple[str]]: contact id, at most one row
    """
    rows = address_rows().subquery()
    return select(rows.c.contact_id).where(rows.c.email == address).limit(1)


def find_contact_id(session: Session, address: str) -> Optional[str]:
    """
    Find the contact owning an address, case-insensitive

    Args:
        session (Session): session
        address (str): address
    Returns:
        Optional[str]: contact id, None when unknown
    """
    match = session.scalars(contact_id_for(address.strip().lower())).first()
    return None if match is None else str(match)


def email_search(pattern: str) -> ColumnElement[bool]:
    """
    Condition matching contacts with any address like a pattern

    Args:
        pattern (str): SQL LIKE pattern
    Returns:
        ColumnElement[bool]: condition on Contact
    """
    extra = select(ContactEmail.contact_id).where(ContactEmail.email.ilike(pattern))
    return or_(Contact.email.ilike(pattern), Contact.id.in_(extra))
