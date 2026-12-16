"""Mail folder tools: mail_folders, move_mail, and search_mail limited to one folder."""

from datetime import datetime
from pathlib import Path
from typing import List, Sequence

import pytest
from conftest import SessionFactory
from sqlalchemy import select

from controllers.assistant import mail_tools, read_tools
from controllers.assistant.registry import ToolArgs, ToolError
from controllers.mail import outbox
from controllers.mail.drafts import DraftContent, save_draft
from db.models import MailAccount, MailFolder, MailMessage, MailOutgoing


@pytest.fixture
def mailbox(assistant_env: Path, session_factory: SessionFactory) -> None:
    """
    Store an account with a Projects folder, one inbox mail and one mail in Projects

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
        db.add(MailFolder(account_id="acc", name="Projects", position=0, delimiter="/"))
        db.add_all(
            [
                MailMessage(id="m1", account_id="acc", folder="INBOX", uid=1, message_id="<a@x>", sender_email="bob@x.org",
                            sender_name="Bob", subject="Budget", date=datetime(2026, 1, 1), body_text="First"),
                MailMessage(id="m2", account_id="acc", folder="Projects", mailbox="folder", uid=1, message_id="<b@x>",
                            sender_email="eve@x.org", sender_name="Eve", subject="Plan", date=datetime(2026, 1, 2),
                            body_text="Second", is_read=False),
            ]
        )
        db.commit()


def test_mail_folders_lists_folders_with_account_address(mailbox: None) -> None:
    """
    mail_folders gives each folder with its account address and counts

    Args:
        mailbox (None): test mail
    """
    assert mail_tools.mail_folders(ToolArgs({})) == [
        {"account": "me@x.org", "folder": "Projects", "unread": 1, "total": 1}
    ]


def test_search_mail_filters_by_folder(mailbox: None) -> None:
    """
    search_mail keeps only the mail of the given folder and shows each mail's folder

    Args:
        mailbox (None): test mail
    """
    rows = read_tools.search_mail(ToolArgs({"folder": "Projects"}))
    assert [(row["id"], row["folder"]) for row in rows] == [("m2", "Projects")]
    assert [row["id"] for row in read_tools.search_mail(ToolArgs({"folder": "INBOX"}))] == ["m1"]


def test_move_mail_moves_into_folder_and_reports_the_rest(
    mailbox: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    move_mail moves through the mail service and lists the ids it could not move

    Args:
        mailbox (None): test mail
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    """
    calls: List[tuple[List[str], str]] = []

    def fake_move(ids: Sequence[str], target: str) -> List[str]:
        """
        Record the move and pretend only m1 moved

        Args:
            ids (Sequence[str]): message ids
            target (str): folder name
        Returns:
            List[str]: moved ids
        """
        calls.append((list(ids), target))
        return ["m1"]

    monkeypatch.setattr(mail_tools.folders, "move_messages", fake_move)
    result = mail_tools.move_mail(ToolArgs({"ids": ["m1", "m2"], "folder": "Projects"}))
    assert result == {"folder": "Projects", "moved": ["m1"], "not_moved": ["m2"]}
    mail_tools.move_mail(ToolArgs({"ids": ["m2"], "folder": "INBOX"}))
    assert calls == [(["m1", "m2"], "Projects"), (["m2"], "INBOX")]


def test_move_mail_refuses_unknown_folder_and_missing_arguments(mailbox: None) -> None:
    """
    move_mail fails clearly on a folder no account has, or without ids

    Args:
        mailbox (None): test mail
    """
    with pytest.raises(ToolError, match="mail_folders"):
        mail_tools.move_mail(ToolArgs({"ids": ["m1"], "folder": "Nope"}))
    with pytest.raises(ToolError, match="ids"):
        mail_tools.move_mail(ToolArgs({"ids": [], "folder": "Projects"}))


@pytest.fixture
def no_sender(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Keep the Outbox sender asleep: queued mail stays in the Outbox

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    monkeypatch.setattr(outbox.OutboxSender, "wake", lambda: None)


def queued(session_factory: SessionFactory) -> List[MailOutgoing]:
    """
    List the Outbox rows

    Args:
        session_factory (SessionFactory): test database
    Returns:
        List[MailOutgoing]: queued messages
    """
    with session_factory() as db:
        return list(db.scalars(select(MailOutgoing)))


def test_forward_mail_queues_forward_with_quote(mailbox: None, no_sender: None, session_factory: SessionFactory) -> None:
    """
    forward_mail queues a Fwd: message from the receiving account, quoting the original

    Args:
        mailbox (None): test mail
        no_sender (None): sender asleep
        session_factory (SessionFactory): test database
    """
    result = mail_tools.forward_mail(ToolArgs({"id": "m1", "to": ["ann@x.org"], "body": "FYI"}))
    assert result["subject"] == "Fwd: Budget"
    [outgoing] = queued(session_factory)
    assert outgoing.account_id == "acc" and outgoing.forward_of_id == "m1" and outgoing.body == "FYI"
    assert "From: Bob <bob@x.org>" in outgoing.quote and outgoing.quote.endswith("First")
    with pytest.raises(ToolError):
        mail_tools.forward_mail(ToolArgs({"id": "m1"}))
    assert mail_tools.forward_subject("Fwd: Plan") == "Fwd: Plan"


def test_send_mail_draft_queues_and_drops_draft(mailbox: None, no_sender: None, session_factory: SessionFactory) -> None:
    """
    send_mail_draft queues the draft as it is and removes it from Drafts

    Args:
        mailbox (None): test mail
        no_sender (None): sender asleep
        session_factory (SessionFactory): test database
    """
    saved = save_draft(DraftContent(account_id="acc", to=["ann@x.org"], subject="Hi", body="Hello"))
    empty = save_draft(DraftContent(account_id="acc", subject="No one"))
    result = mail_tools.send_mail_draft(ToolArgs({"draft_id": saved["id"]}))
    assert result["to"] == ["ann@x.org"]
    [outgoing] = queued(session_factory)
    assert outgoing.subject == "Hi" and outgoing.body == "Hello"
    with pytest.raises(ToolError):
        mail_tools.send_mail_draft(ToolArgs({"draft_id": saved["id"]}))
    with pytest.raises(ToolError):
        mail_tools.send_mail_draft(ToolArgs({"draft_id": empty["id"]}))
