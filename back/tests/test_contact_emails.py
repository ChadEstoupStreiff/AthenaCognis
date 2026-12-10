"""Contacts with several email addresses: storage, lookup, search and the contacts API."""

import asyncio

import pytest
from conftest import SessionFactory
from sqlalchemy import Engine

import views.contacts
from controllers import contact_emails
from db.migrate import migrate_contact_emails
from db.models import Contact


def test_set_emails_keeps_primary_and_extras(session_factory: SessionFactory) -> None:
    """
    Store the first address as primary, the others as extras, without blanks or duplicates

    Args:
        session_factory (SessionFactory): test database
    Returns:
        None
    """
    with session_factory() as db:
        contact = Contact(id="c-ann", name="Ann")
        db.add(contact)
        db.flush()
        contact_emails.set_emails(db, contact, [" ann@x.org ", "", None, "ANN@x.org", "ann@home.org"])
        db.commit()
        assert contact.email == "ann@x.org"
        assert contact_emails.emails_of(db, contact) == ["ann@x.org", "ann@home.org"]
        contact_emails.set_emails(db, contact, [])
        db.commit()
        assert contact.email is None
        assert contact_emails.emails_of(db, contact) == []


def test_lookup_and_search_cover_extra_emails(session_factory: SessionFactory) -> None:
    """
    Find a contact by any of its addresses, case-insensitive, and search them

    Args:
        session_factory (SessionFactory): test database
    Returns:
        None
    """
    with session_factory() as db:
        ann = Contact(id="c-ann", name="Ann")
        bob = Contact(id="c-bob", name="Bob", email="bob@x.org")
        db.add_all([ann, bob])
        db.flush()
        contact_emails.set_emails(db, ann, ["ann@x.org", "Ann@Home.org"])
        db.commit()
        assert contact_emails.find_contact_id(db, "ANN@home.org") == "c-ann"
        assert contact_emails.find_contact_id(db, "bob@x.org") == "c-bob"
        assert contact_emails.find_contact_id(db, "eve@x.org") is None
        found = db.query(Contact).filter(contact_emails.email_search("%home%")).all()
        assert [contact.id for contact in found] == ["c-ann"]
        assert contact_emails.emails_by_contact(db, [ann, bob]) == {
            "c-ann": ["ann@x.org", "Ann@Home.org"],
            "c-bob": ["bob@x.org"],
        }


def test_contacts_api_reads_and_writes_email_lists(
    session_factory: SessionFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Create and update a contact with an emails list; a lone email still works

    Args:
        session_factory (SessionFactory): test database
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    monkeypatch.setattr(views.contacts, "get_db", session_factory)
    request = views.contacts.ContactUpsertRequest(name="Ann", emails=["ann@x.org", "ann@home.org"])
    contact_id = asyncio.run(views.contacts.create_contact(request))["id"]
    contact = asyncio.run(views.contacts.get_contact(contact_id))
    assert (contact["email"], contact["emails"]) == ("ann@x.org", ["ann@x.org", "ann@home.org"])
    listed = asyncio.run(views.contacts.list_contacts(search="home"))
    assert [row["emails"] for row in listed] == [["ann@x.org", "ann@home.org"]]
    legacy = views.contacts.ContactUpsertRequest(name="Ann", email="ann@new.org")
    asyncio.run(views.contacts.update_contact(contact_id, legacy))
    assert asyncio.run(views.contacts.get_contact(contact_id))["emails"] == ["ann@new.org"]


def test_migration_splits_legacy_email_lists(session_factory: SessionFactory) -> None:
    """
    Split a legacy "a, b; c" email field into primary and extras, leave single ones alone

    Args:
        session_factory (SessionFactory): test database
    Returns:
        None
    """
    with session_factory() as db:
        db.add_all(
            [
                Contact(id="c-ann", name="Ann", email="ann@x.org, ann@home.org;ann@lab.org"),
                Contact(id="c-bob", name="Bob", email="bob@x.org"),
            ]
        )
        db.commit()
        engine = db.get_bind()
    assert isinstance(engine, Engine)
    assert migrate_contact_emails(engine) == 1
    assert migrate_contact_emails(engine) == 0
    with session_factory() as db:
        ann = db.get(Contact, "c-ann")
        assert ann is not None
        assert contact_emails.emails_of(db, ann) == ["ann@x.org", "ann@home.org", "ann@lab.org"]
