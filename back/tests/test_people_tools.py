"""Mail & people tools: mail_thread, draft_mail (with attachments), add_contact, update_contact."""

from datetime import datetime
from pathlib import Path

import pytest
from conftest import SessionFactory

from controllers.assistant import people_tools, read_tools, scratch_tools
from controllers.assistant.registry import ToolArgs, ToolError
from controllers.mail import uploads
from db.models import Contact, MailAccount, MailDraft, MailMessage


@pytest.fixture
def mailbox(assistant_env: Path, session_factory: SessionFactory) -> None:
    """
    Store an account and a two-message conversation

    Args:
        assistant_env (Path): test environment
        session_factory (SessionFactory): test database
    Returns:
        None
    """
    with session_factory() as db:
        db.add(
            MailAccount(id="acc", label="Me", email="me@x.org", username="me", password="p", imap_host="i",
                        imap_port=993, smtp_host="s", smtp_port=465)
        )
        db.add_all(
            [
                MailMessage(id="m1", account_id="acc", folder="INBOX", uid=1, message_id="<a@x>", sender_email="bob@x.org",
                            sender_name="Bob", subject="Budget", date=datetime(2026, 1, 1), body_text="First"),
                MailMessage(id="m2", account_id="acc", folder="INBOX", uid=2, message_id="<b@x>", thread_refs="<a@x>",
                            sender_email="me@x.org", sender_name="Me", subject="Re: Budget", date=datetime(2026, 1, 2),
                            body_text="Second"),
            ]
        )
        db.commit()


def test_mail_thread_oldest_first(mailbox: None) -> None:
    """
    Read the whole conversation from either message

    Args:
        mailbox (None): test mail
    Returns:
        None
    """
    thread = people_tools.mail_thread(ToolArgs({"id": "m2"}))
    assert [message["body"] for message in thread] == ["First", "Second"]
    with pytest.raises(ToolError):
        people_tools.mail_thread(ToolArgs({"id": "nope"}))


def test_reply_draft_fills_recipient_and_subject(mailbox: None, session_factory: SessionFactory) -> None:
    """
    Save a reply in Drafts with the sender as recipient and a "Re:" subject

    Args:
        mailbox (None): test mail
        session_factory (SessionFactory): test database
    Returns:
        None
    """
    result = people_tools.draft_mail(ToolArgs({"reply_to_id": "m1", "body": "Thanks!"}))
    assert (result["to"], result["subject"]) == (["bob@x.org"], "Re: Budget")
    with session_factory() as db:
        draft = db.get(MailDraft, result["draft_id"])
        assert (draft.kind, draft.reply_to_id, draft.body) == ("reply", "m1", "Thanks!")



def test_update_mail_draft_changes_only_given_fields(mailbox: None, session_factory: SessionFactory) -> None:
    """
    Revise a draft's body and keep its recipients and subject; refuse unknown drafts

    Args:
        mailbox (None): test mail
        session_factory (SessionFactory): test database
    Returns:
        None
    """
    saved = people_tools.draft_mail(ToolArgs({"reply_to_id": "m1", "body": "Thanks!"}))
    updated = people_tools.update_mail_draft(ToolArgs({"draft_id": saved["draft_id"], "body": "Thanks a lot!"}))
    assert (updated["to"], updated["subject"]) == (["bob@x.org"], "Re: Budget")
    with session_factory() as db:
        draft = db.get(MailDraft, saved["draft_id"])
        assert (draft.body, draft.kind, draft.reply_to_id) == ("Thanks a lot!", "reply", "m1")
    with pytest.raises(ToolError, match="not found"):
        people_tools.update_mail_draft(ToolArgs({"draft_id": "gone", "body": "x"}))

def test_draft_attachments_add_and_remove(
    mailbox: None, assistant_env: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Attach library and temporary files to a draft, add and remove them later, refuse unknown ones

    Args:
        mailbox (None): test mail
        assistant_env (Path): library root
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
        tmp_path (Path): temporary folder
    Returns:
        None
    """
    monkeypatch.setattr(uploads, "UPLOAD_DIR", tmp_path / "uploads")
    report = assistant_env / "2026-01-01" / "docs" / "report.pdf"
    report.parent.mkdir(parents=True)
    report.write_bytes(b"%PDF")
    notes = str(scratch_tools.create_temp_file(ToolArgs({"name": "Notes", "content": "# Notes"}))["path"])
    saved = people_tools.draft_mail(ToolArgs({"to": ["bob@x.org"], "body": "Hi", "attachments": [str(report), notes]}))
    assert saved["attachments"] == ["report.pdf", "Notes.md"]
    updated = people_tools.update_mail_draft(
        ToolArgs({"draft_id": saved["draft_id"], "remove_attachments": ["report.pdf"], "add_attachments": [notes]})
    )
    assert updated["attachments"] == ["Notes.md", "Notes.md"]
    with pytest.raises(ToolError, match="No attachment named"):
        people_tools.update_mail_draft(ToolArgs({"draft_id": saved["draft_id"], "remove_attachments": ["x.pdf"]}))
    with pytest.raises(ToolError, match="No library file"):
        people_tools.draft_mail(ToolArgs({"to": ["bob@x.org"], "body": "Hi", "attachments": ["missing.pdf"]}))


def test_new_draft_needs_a_recipient(mailbox: None) -> None:
    """
    Refuse a new mail without recipient, and an unknown sending account

    Args:
        mailbox (None): test mail
    Returns:
        None
    """
    with pytest.raises(ToolError, match="recipient"):
        people_tools.draft_mail(ToolArgs({"body": "Hi"}))
    with pytest.raises(ToolError, match="me@x.org"):
        people_tools.draft_mail(ToolArgs({"body": "Hi", "to": ["a@b.c"], "account": "other@x.org"}))


def test_contacts_add_and_update(assistant_env: Path, session_factory: SessionFactory) -> None:
    """
    Add a contact, refuse a duplicate email (extras too), update fields, add an email and notes

    Args:
        assistant_env (Path): test environment
        session_factory (SessionFactory): test database
    Returns:
        None
    """
    added = people_tools.add_contact(ToolArgs({"name": "Ada Lovelace", "email": "ada@x.org", "role": "Analyst"}))
    with pytest.raises(ToolError, match="already exists"):
        people_tools.add_contact(ToolArgs({"name": "Ada", "email": "ADA@x.org"}))
    people_tools.update_contact(ToolArgs({"id": added["id"], "company": "Babbage Ltd", "add_note": "Met in London"}))
    updated = people_tools.update_contact(ToolArgs({"id": added["id"], "add_note": "Likes engines", "add_email": "ada@home.org"}))
    assert updated["other_emails"] == ["ada@home.org"]
    with pytest.raises(ToolError, match="already exists"):
        people_tools.add_contact(ToolArgs({"name": "Ada", "email": "Ada@Home.org"}))
    with session_factory() as db:
        contact = db.get(Contact, added["id"])
        assert (contact.company, contact.role) == ("Babbage Ltd", "Analyst")
        assert contact.notes == "Met in London\n\nLikes engines"


def test_empty_queries_list_everything(mailbox: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Read a missing or empty query as "all": the latest mail, everyone, the newest files

    Args:
        mailbox (None): test mail
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    people_tools.add_contact(ToolArgs({"name": "Bea"}))
    people_tools.add_contact(ToolArgs({"name": "Ada"}))
    latest = read_tools.search_mail(ToolArgs({"query": ""}))
    assert [row["id"] for row in latest] == ["m2", "m1"]
    assert [row["name"] for row in read_tools.find_contacts(ToolArgs({}))] == ["Ada", "Bea"]
    library = ["/shared/2026-01-01/a.pdf", "/shared/2026-03-01/c.pdf", "/shared/2026-02-01/b.pdf"]
    monkeypatch.setattr(read_tools.FileManager, "search_files", lambda **filters: library)
    monkeypatch.setattr(read_tools, "file_entry", lambda path: {"path": path})
    newest = read_tools.search_files(ToolArgs({"query": " ", "limit": 2}))
    assert [row["path"] for row in newest] == ["/shared/2026-03-01/c.pdf", "/shared/2026-02-01/b.pdf"]
