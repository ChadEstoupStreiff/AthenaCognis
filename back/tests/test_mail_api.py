from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import datetime, timedelta
from email.message import EmailMessage
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import Engine, create_engine, event, select, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import views.mail
from controllers.contact_emails import set_emails
from controllers.mail import (
    activity_flags,
    ai_routing,
    batch,
    live_events,
    outbox,
    rule_conditions,
    service,
    store,
    sync_progress,
    transport,
    trash,
    unsubscribe,
    uploads,
)
from controllers.mail import folders as folders_module
from controllers.mail import rules as rules_module
from controllers.mail.imap_client import (
    FetchedMail,
    MailServerError,
    ServerFolder,
    find_copy_uid,
)
from controllers.mail.llm import MailAiError
from controllers.mail.parser import ParsedMail, parse_message
from controllers.mail.smtp_client import OutgoingMail
from db import Contact, MailAccount, MailActivityFlag, MailDraft, MailMessage
from db.migrate import backfill_thread_roots, migrate_activity_flags
from db.models import Base

ACCOUNT_ID = "acc-1"
BASE_DATE = datetime(2026, 11, 17, 9, 0)

SessionFactory = Callable[[], Session]


@pytest.fixture
def factory(monkeypatch: pytest.MonkeyPatch) -> Iterator[SessionFactory]:
    """
    Point the mail store to an in-memory SQLite database holding one account

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        Iterator[SessionFactory]: session factory
    """
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    session_factory: SessionFactory = sessionmaker(bind=engine)
    monkeypatch.setattr(store, "get_db", session_factory)
    monkeypatch.setattr(trash, "get_setting", lambda key: None)
    with store.session_scope() as session:
        session.add(
            MailAccount(
                id=ACCOUNT_ID,
                label="Me",
                email="me@x.org",
                username="me@x.org",
                password="secret",
                imap_host="imap.x.org",
                imap_port=993,
                smtp_host="smtp.x.org",
                smtp_port=465,
            )
        )
    yield session_factory
    engine.dispose()


@pytest.fixture
def client(factory: SessionFactory) -> TestClient:
    """
    Test client of the mail router

    Args:
        factory (SessionFactory): database fixture
    Returns:
        TestClient: client
    """
    app = FastAPI()
    app.include_router(views.mail.router)
    return TestClient(app)


def parsed(
    uid: int, sender: str, category: str = "person", is_read: bool = False
) -> ParsedMail:
    """
    Build a parsed message

    Args:
        uid (int): UID (also orders dates)
        sender (str): address
        category (str): category
        is_read (bool): server read state
    Returns:
        ParsedMail: message
    """
    return ParsedMail(
        uid=uid,
        folder="INBOX",
        message_id=f"<{uid}@x>",
        thread_refs=None,
        sender_email=sender,
        sender_name=sender.split("@")[0],
        recipients="me@x.org",
        cc="",
        subject=f"Mail {uid}",
        date=BASE_DATE + timedelta(minutes=uid),
        snippet="body",
        body_text="body",
        body_html=None,
        category=category,
        is_read=is_read,
    )


def seed(mails: list[ParsedMail]) -> None:
    """
    Store messages in the test account

    Args:
        mails (list[ParsedMail]): messages
    """
    with store.session_scope() as session:
        store.save_messages(session, ACCOUNT_ID, mails)


def subjects(client: TestClient, view: str, sender: str | None = None) -> list[str]:
    """
    Subjects listed in a view

    Args:
        client (TestClient): client
        view (str): view
        sender (str | None): sender filter
    Returns:
        list[str]: subjects, newest first
    """
    params = {"view": view, **({"sender": sender} if sender else {})}
    response = client.get("/mail/messages", params=params)
    assert response.status_code == 200, response.text
    return [row["subject"] for row in response.json()]


def test_views_follow_sender_flags_and_contacts(client: TestClient) -> None:
    """
    Rank messages: VIP and contacts high, unknown people normal, automated low, blocked hidden

    Returns:
        None
    """
    seed(
        [
            parsed(1, "boss@x.org"),
            parsed(2, "stranger@x.org"),
            parsed(3, "news@x.org", category="newsletter"),
            parsed(4, "spam@x.org"),
            parsed(5, "friend@x.org"),
        ]
    )
    with store.session_scope() as session:
        session.add(Contact(name="Friend", email="Friend@x.org"))
    client.put("/mail/senders/boss@x.org", json={"flag": "vip"})
    client.put("/mail/senders/spam@x.org", json={"flag": "blocked"})

    assert subjects(client, "priority") == ["Mail 5", "Mail 1"]
    assert subjects(client, "inbox") == ["Mail 5", "Mail 2", "Mail 1"]
    assert subjects(client, "others") == ["Mail 3"]
    assert subjects(client, "blocked") == ["Mail 4"]
    assert "Mail 4" not in subjects(client, "all")
    assert client.get("/mail/counts").json()["priority"] == 2


def add_account(account_id: str, mails: list[ParsedMail]) -> None:
    """
    Store an extra account and its messages

    Args:
        account_id (str): account id (also the address local part)
        mails (list[ParsedMail]): messages
    """
    with store.session_scope() as session:
        session.add(
            MailAccount(
                id=account_id,
                label=account_id,
                email=f"{account_id}@x.org",
                username=f"{account_id}@x.org",
                password="secret",
                imap_host="imap.x.org",
                imap_port=993,
                smtp_host="smtp.x.org",
                smtp_port=465,
            )
        )
    with store.session_scope() as session:
        store.save_messages(session, account_id, mails)


def test_views_filter_on_several_accounts(client: TestClient) -> None:
    """
    List, counts and mark-all-read keep only the selected accounts

    Returns:
        None
    """
    seed([parsed(1, "a@x.org")])
    add_account("acc-2", [parsed(2, "b@x.org")])
    add_account("acc-3", [parsed(3, "c@x.org")])
    selected = {"view": "inbox", "account_ids": f"{ACCOUNT_ID},acc-2"}

    listed = client.get("/mail/messages", params=selected).json()
    counts = client.get("/mail/counts", params={"account_ids": "acc-2,acc-3"}).json()
    marked = client.post(
        "/mail/messages/read-all", json={"view": "inbox", "account_ids": ["acc-3"]}
    ).json()

    assert [row["subject"] for row in listed] == ["Mail 2", "Mail 1"]
    assert counts["inbox"] == 2
    assert marked == {"marked": 1}
    assert len(client.get("/mail/messages", params={"view": "unread"}).json()) == 2


def test_muted_sender_mail_arrives_read(client: TestClient) -> None:
    """
    New messages of a muted sender are stored read and land in "others"

    Returns:
        None
    """
    client.put("/mail/senders/chatty@x.org", json={"flag": "muted"})
    seed([parsed(1, "chatty@x.org")])
    rows = client.get("/mail/messages", params={"view": "others"}).json()
    assert [(row["subject"], row["is_read"]) for row in rows] == [("Mail 1", True)]
    assert subjects(client, "unread") == []


def test_set_state_updates_locally_and_pushes_to_server(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Mark read locally and push \\Seen to IMAP

    Returns:
        None
    """
    pushed: list[tuple[int, str, bool]] = []

    def fake_store_flag(
        login: object, folder: str, uid: int, flag: str, on: bool
    ) -> None:
        pushed.append((uid, flag, on))

    monkeypatch.setattr(transport, "store_flag", fake_store_flag)
    seed([parsed(9, "a@x.org")])
    message_id = client.get("/mail/messages").json()[0]["id"]
    response = client.patch(f"/mail/messages/{message_id}", json={"is_read": True})
    assert response.json() == {"server_error": None}
    assert pushed == [(9, "\\Seen", True)]
    assert client.get(f"/mail/messages/{message_id}").json()["is_read"] is True


def test_summarize_stores_ai_triage(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Store the AI summary; the removed "needs_reply" view is refused

    Returns:
        None
    """
    answer = '{"summary": "Asks a question.", "needs_reply": true, "action": "Answer"}'
    monkeypatch.setattr(views.mail, "LLM", lambda prompt: answer)
    seed([parsed(1, "a@x.org")])
    message_id = client.get("/mail/messages").json()[0]["id"]
    body = client.post(f"/mail/messages/{message_id}/summarize").json()
    assert (body["summary"], body["needs_reply"]) == ("Asks a question.", True)
    refused = client.get("/mail/messages", params={"view": "needs_reply"})
    assert refused.status_code == 400


def test_link_contact_creates_contact_once(client: TestClient) -> None:
    """
    Create the People contact of a sender once and raise its priority

    Returns:
        None
    """
    seed([parsed(1, "new@x.org")])
    first = client.post("/mail/senders/new@x.org/contact").json()["contact_id"]
    second = client.post("/mail/senders/new@x.org/contact").json()["contact_id"]
    assert first == second
    assert subjects(client, "priority") == ["Mail 1"]


def test_rejects_unknown_view_and_flag(client: TestClient) -> None:
    """
    Validate view names and sender flags

    Returns:
        None
    """
    assert client.get("/mail/messages", params={"view": "nope"}).status_code == 400
    assert client.put("/mail/senders/a@x.org", json={"flag": "nope"}).status_code == 422


def test_accounts_hide_password(client: TestClient) -> None:
    """
    Never return the stored password

    Returns:
        None
    """
    accounts = client.get("/mail/accounts").json()
    assert accounts[0]["email"] == "me@x.org"
    assert "password" not in accounts[0]


def test_last_uid_and_mark_all_read(factory: SessionFactory) -> None:
    """
    Track the highest UID and mark a whole view read

    Returns:
        None
    """
    seed([parsed(3, "a@x.org"), parsed(8, "b@x.org", is_read=True)])
    with store.session_scope() as session:
        assert store.last_uid(session, ACCOUNT_ID, "inbox") == 8
    assert service.mark_all_read((), "inbox") == 1


def test_create_account_rejects_email_with_spaces(client: TestClient) -> None:
    """
    Refuse an email that is not a single bare address

    Returns:
        None
    """
    body = {
        "email": "Chad me@x.org",
        "password": "pw",
        "imap_host": "imap.x.org",
        "imap_port": 993,
        "smtp_host": "smtp.x.org",
        "smtp_port": 465,
    }
    response = client.post("/mail/accounts", json=body)
    assert response.status_code == 422
    assert "single address" in response.text


class FakeTransport:
    """Transport returning canned EWS-like messages per mailbox."""

    def __init__(
        self,
        fetched: list[FetchedMail],
        sent: list[FetchedMail] | None = None,
        folders: dict[str, list[FetchedMail]] | None = None,
    ) -> None:
        """
        Store the messages to return

        Args:
            fetched (list[FetchedMail]): inbox messages
            sent (list[FetchedMail] | None): Sent messages
            folders (dict[str, list[FetchedMail]] | None): other folders' messages
        """
        self.boxes = {"inbox": fetched, "sent": sent or []}
        self.folders = folders or {}
        self.cursors: list[transport.FetchCursor] = []
        self.moves: list[tuple[list[int], str]] = []
        # New UID per moved UID (absent = the server does not tell).
        self.copy_uids: dict[int, int] = {}

    def list_folders(self) -> list[ServerFolder]:
        """
        Name the other folders ("/" separated)

        Returns:
            list[ServerFolder]: folders
        """
        return [ServerFolder(name, "/") for name in self.folders]

    def move(
        self, refs: list[transport.MessageRef], target: str
    ) -> list[transport.MovedMail]:
        """
        Record a move and answer with the configured new UIDs

        Args:
            refs (list[transport.MessageRef]): messages
            target (str): target folder
        Returns:
            list[transport.MovedMail]: every message, moved
        """
        self.moves.append(([ref.uid for ref in refs], target))
        return [transport.MovedMail(ref, self.copy_uids.get(ref.uid)) for ref in refs]

    def fetch_folders(
        self, cursors: dict[str, transport.FetchCursor], limit: int
    ) -> list[transport.FetchBatch]:
        """
        Return the canned messages of each folder above the stored UID

        Args:
            cursors (dict[str, transport.FetchCursor]): stored state per folder
            limit (int): unused
        Returns:
            list[transport.FetchBatch]: messages per folder
        """
        return [
            transport.FetchBatch(
                name, [m for m in self.folders[name] if m.uid > cursor.last_uid]
            )
            for name, cursor in cursors.items()
        ]

    def fetch(
        self, mailbox: transport.MailboxKind, cursor: transport.FetchCursor, limit: int
    ) -> transport.FetchBatch:
        """
        Return the canned messages of a mailbox not known yet

        Args:
            mailbox (transport.MailboxKind): inbox or sent
            cursor (transport.FetchCursor): stored state
            limit (int): unused
        Returns:
            transport.FetchBatch: folder and messages
        """
        if mailbox == "inbox":
            self.cursors.append(cursor)
        mails = [m for m in self.boxes[mailbox] if m.remote_id not in cursor.known_ids]
        return transport.FetchBatch(mailbox.upper(), mails)


def test_sync_stores_remote_ids_and_skips_known(
    factory: SessionFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Store the Exchange item id and pass it back as known on the next sync

    Returns:
        None
    """
    raw = make_raw("Sub", "body")
    fake = FakeTransport([FetchedMail(1, raw, False, False, remote_id="AAMk=1")])
    monkeypatch.setattr(service, "transport_for", lambda link: fake)
    assert service.sync_account(ACCOUNT_ID).fetched == 1
    assert service.sync_account(ACCOUNT_ID).fetched == 0
    assert fake.cursors[1].known_ids == {"AAMk=1"}
    assert fake.cursors[1].last_uid == 1


def test_sync_publishes_live_event_only_when_mail_was_stored(
    factory: SessionFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Tell the open browser streams about new mail, stay silent on empty syncs

    Returns:
        None
    """
    published: list[live_events.MailEvent] = []
    monkeypatch.setattr(live_events, "publish", published.append)
    fake = FakeTransport([FetchedMail(1, make_raw("Sub", "body"), False, False, remote_id="r1")])
    monkeypatch.setattr(service, "transport_for", lambda link: fake)
    service.sync_account(ACCOUNT_ID)
    service.sync_account(ACCOUNT_ID)
    assert published == [live_events.MailEvent("synced", ACCOUNT_ID, 1)]


def test_sync_reports_steps_then_clears_them(
    factory: SessionFactory, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Record each sync step for the progress route and clear it when the sync ends

    Returns:
        None
    """
    fake = FakeTransport([])
    seen: list[str] = []
    real_fetch = fake.fetch

    def spying_fetch(
        mailbox: transport.MailboxKind, cursor: transport.FetchCursor, limit: int
    ) -> transport.FetchBatch:
        """
        Capture the progress route answer while a mailbox is fetched

        Args:
            mailbox (transport.MailboxKind): inbox or sent
            cursor (transport.FetchCursor): stored state
            limit (int): maximum messages
        Returns:
            transport.FetchBatch: canned messages
        """
        seen.extend(item["step"] for item in client.get("/mail/sync/progress").json())
        return real_fetch(mailbox, cursor, limit)

    monkeypatch.setattr(fake, "fetch", spying_fetch)
    monkeypatch.setattr(service, "transport_for", lambda link: fake)
    service.sync_account(ACCOUNT_ID)
    assert seen == [sync_progress.STEP_INBOX, sync_progress.STEP_SENT]
    assert client.get("/mail/sync/progress").json() == []


def make_raw(subject: str, body: str) -> bytes:
    """
    Build raw message bytes

    Args:
        subject (str): subject
        body (str): text body
    Returns:
        bytes: RFC 822 message
    """
    message = EmailMessage()
    message["From"] = "Ann <ann@x.org>"
    message["Subject"] = subject
    message["Date"] = "Tue, 17 Nov 2026 09:30:00 +0000"
    message.set_content(body)
    return message.as_bytes()


def test_ews_account_sends_through_ews_endpoint(client: TestClient) -> None:
    """
    Accept an Exchange account without SMTP server; reject IMAP without one

    Returns:
        None
    """
    form = {"email": "me@corp.org", "password": "pw", "imap_host": "mail.corp.org"}
    imap = client.post("/mail/accounts", json={**form, "imap_port": 993})
    assert imap.status_code == 422
    assert "SMTP server required" in imap.text
    account = MailAccount()
    body = views.mail.AccountBody.parse_obj(
        {**form, "protocol": "ews", "imap_port": 443}
    )
    store.apply_account(account, body.to_input())
    assert (account.smtp_host, account.smtp_port) == ("mail.corp.org", 443)
    assert store.link_of(account).protocol == "ews"


def test_account_color_is_validated_and_stored() -> None:
    """
    Store a lowercase hex color; reject anything else

    Returns:
        None
    """
    form = {"email": "me@x.org", "imap_host": "imap.x.org", "imap_port": 993}
    form |= {"smtp_host": "smtp.x.org"}
    account = MailAccount()
    body = views.mail.AccountBody.parse_obj({**form, "color": "#AABBCC"})
    store.apply_account(account, body.to_input())
    assert account.color == "#aabbcc"
    assert store.account_view(account)["color"] == "#aabbcc"
    with pytest.raises(ValueError, match="Color"):
        views.mail.AccountBody.parse_obj({**form, "color": "red"})


def test_messages_of_contact_match_email_and_linked_senders(client: TestClient) -> None:
    """
    List mail from a contact's own address and from senders linked to it

    Returns:
        None
    """
    seed([parsed(1, "ann@x.org"), parsed(2, "ann@home.org"), parsed(3, "bob@x.org")])
    with store.session_scope() as session:
        session.add(Contact(id="c-ann", name="Ann", email="Ann@x.org"))
        session.flush()
        store.get_sender(session, "ann@home.org").contact_id = "c-ann"
    rows = client.get("/mail/messages", params={"view": "all", "contact_id": "c-ann"})
    assert [row["subject"] for row in rows.json()] == ["Mail 2", "Mail 1"]


def test_account_signature_is_stored_and_returned() -> None:
    """
    Keep the signature (trailing newlines trimmed) and expose it

    Returns:
        None
    """
    form = {"email": "me@x.org", "imap_host": "imap.x.org", "imap_port": 993}
    form |= {"smtp_host": "smtp.x.org", "signature": "Chad\nPhD student\n\n"}
    account = MailAccount()
    store.apply_account(account, views.mail.AccountBody.parse_obj(form).to_input())
    assert store.account_view(account)["signature"] == "Chad\nPhD student"


def test_sent_mail_has_own_view_and_stays_out_of_inbox(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Store Sent folder mail as read in the "sent" view only, without a sender row

    Returns:
        None
    """
    inbox = [FetchedMail(1, make_raw("Question", "x"), False, False, remote_id="i1")]
    sent = [FetchedMail(1, make_raw("My answer", "y"), False, False, remote_id="s1")]
    fake = FakeTransport(inbox, sent)
    monkeypatch.setattr(service, "transport_for", lambda link: fake)
    assert service.sync_account(ACCOUNT_ID).fetched == 2
    sent_rows = client.get("/mail/messages", params={"view": "sent"}).json()
    assert [(row["subject"], row["is_read"]) for row in sent_rows] == [
        ("My answer", True)
    ]
    assert subjects(client, "all") == ["Question"]


def test_pinned_mail_lists_first_and_has_a_view(client: TestClient) -> None:
    """
    Pin a message: it heads the list and appears in "pinned"

    Returns:
        None
    """
    seed([parsed(1, "a@x.org"), parsed(2, "b@x.org")])
    oldest = client.get("/mail/messages").json()[-1]["id"]
    client.patch(f"/mail/messages/{oldest}", json={"is_pinned": True})
    assert subjects(client, "inbox") == ["Mail 1", "Mail 2"]
    assert subjects(client, "pinned") == ["Mail 1"]
    assert client.get("/mail/counts").json()["pinned"] == 1


def test_pinned_mail_keeps_date_order_when_not_pinned_first(client: TestClient) -> None:
    """
    List with pinned_first off: pinned mail stays in date order

    Returns:
        None
    """
    seed([parsed(1, "a@x.org"), parsed(2, "b@x.org")])
    oldest = client.get("/mail/messages").json()[-1]["id"]
    client.patch(f"/mail/messages/{oldest}", json={"is_pinned": True})
    rows = client.get("/mail/messages", params={"pinned_first": False}).json()
    assert [row["subject"] for row in rows] == ["Mail 2", "Mail 1"]


def test_activity_flag_is_stored_locally(client: TestClient) -> None:
    """
    Flag a message for the Activity feed and read the flag back

    Returns:
        None
    """
    seed([parsed(1, "a@x.org")])
    row = client.get("/mail/messages").json()[0]
    assert row["activity_flagged_at"] is None
    client.patch(f"/mail/messages/{row['id']}", json={"is_activity": True})
    detail = client.get(f"/mail/messages/{row['id']}").json()
    assert detail["activity_flagged_at"] is not None
    client.patch(f"/mail/messages/{row['id']}", json={"is_activity": False})
    assert (
        client.get(f"/mail/messages/{row['id']}").json()["activity_flagged_at"] is None
    )


def test_unflag_keeps_activity_flags_of_earlier_days(client: TestClient) -> None:
    """
    Unflag only the current activity flag, earlier days stay in history

    Returns:
        None
    """
    seed([parsed(1, "a@x.org")])
    yesterday = datetime(2026, 11, 18, 10)
    with store.session_scope() as session:
        message = session.scalars(select(MailMessage)).one()
        activity_flags.flag(session, message, yesterday)
        activity_flags.flag(session, message, yesterday + timedelta(days=1))
        activity_flags.unflag(session, message)
        assert message.activity_flagged_at is None
    with store.session_scope() as session:
        kept = session.scalars(select(MailActivityFlag.flagged_at)).all()
    assert kept == [yesterday]


def test_legacy_activity_column_becomes_flag_history(factory: SessionFactory) -> None:
    """
    Convert legacy is_activity flags to one flag at the message date, then drop the column

    Args:
        factory (SessionFactory): session factory of the test database
    Returns:
        None
    """
    seed([parsed(1, "a@x.org"), parsed(2, "b@x.org")])
    with factory() as session:
        engine = session.get_bind()
        assert isinstance(engine, Engine)
    with engine.begin() as connection:
        connection.execute(
            text("ALTER TABLE mail_message ADD COLUMN is_activity BOOLEAN DEFAULT 0")
        )
        connection.execute(
            text(
                "UPDATE mail_message SET is_activity = 1 WHERE sender_email = 'a@x.org'"
            )
        )
    assert migrate_activity_flags(engine) == 1
    assert migrate_activity_flags(engine) == 0
    with store.session_scope() as session:
        flagged = session.execute(
            select(MailMessage.date, MailActivityFlag.flagged_at).join(
                MailActivityFlag, MailActivityFlag.message_id == MailMessage.id
            )
        ).all()
    assert [date for date, _ in flagged] == [moment for _, moment in flagged]
    assert len(flagged) == 1


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("04:00", timedelta(hours=4)),
        ("23:30", timedelta(hours=23, minutes=30)),
        ("24:00", timedelta(hours=4)),
        (None, timedelta(hours=4)),
    ],
)
def test_parse_reset_time(value: object, expected: timedelta) -> None:
    """
    Read "HH:MM" reset times, falling back to 04:00 when invalid

    Args:
        value (object): stored setting
        expected (timedelta): offset from midnight
    Returns:
        None
    """
    assert activity_flags.parse_reset(value) == expected


def test_extra_contact_emails_match_mail(client: TestClient) -> None:
    """
    Treat mail from any address of a contact as from that contact

    Returns:
        None
    """
    seed([parsed(1, "ann@x.org"), parsed(2, "ann@home.org"), parsed(3, "bob@x.org")])
    with store.session_scope() as session:
        contact = Contact(id="c-ann", name="Ann", email="ann@x.org")
        session.add(contact)
        session.flush()
        set_emails(session, contact, ["ann@x.org", "Ann@Home.org"])
    rows = client.get("/mail/messages", params={"view": "all"}).json()
    assert {row["sender_email"]: row["contact_id"] for row in rows} == {
        "ann@x.org": "c-ann",
        "ann@home.org": "c-ann",
        "bob@x.org": None,
    }
    mine = client.get("/mail/messages", params={"view": "all", "contact_id": "c-ann"}).json()
    assert [row["subject"] for row in mine] == ["Mail 2", "Mail 1"]


def test_rows_carry_the_sender_contact_for_its_photo(client: TestClient) -> None:
    """
    Expose the People contact of a sender (same email or linked) in list rows

    Returns:
        None
    """
    seed([parsed(1, "ann@x.org"), parsed(2, "bob@x.org")])
    with store.session_scope() as session:
        session.add(Contact(id="c-ann", name="Ann", email="ANN@x.org"))
    rows = client.get("/mail/messages", params={"view": "all"}).json()
    assert {row["sender_email"]: row["contact_id"] for row in rows} == {
        "ann@x.org": "c-ann",
        "bob@x.org": None,
    }


def test_search_filters_combine(client: TestClient) -> None:
    """
    Filter by sender text, recipients, subject, dates, category, unread and attachments

    Returns:
        None
    """
    news = parsed(3, "news@shop.org", category="newsletter")
    seed([parsed(1, "ann@x.org"), parsed(2, "bob@y.org", is_read=True), news])
    with store.session_scope() as session:
        message = session.scalars(select(MailMessage).where(MailMessage.uid == 1)).one()
        message.attachments = '["a.pdf"]'
        message.recipients = "team@x.org"

    def filtered(**params: str) -> list[str]:
        """
        Subjects of the "all" view with filters

        Args:
            params (str): query parameters
        Returns:
            list[str]: subjects
        """
        rows = client.get("/mail/messages", params={"view": "all", **params}).json()
        return [row["subject"] for row in rows]

    assert filtered(from_text="BOB") == ["Mail 2"]
    assert filtered(to_text="team@") == ["Mail 1"]
    assert filtered(subject_text="ail 2") == ["Mail 2"]
    assert filtered(subject_text="  ") == ["Mail 3", "Mail 2", "Mail 1"]
    assert filtered(attachments="true") == ["Mail 1"]
    assert filtered(unread="true", category="person") == ["Mail 1"]
    assert filtered(category="newsletter") == ["Mail 3"]
    assert filtered(since="2026-11-17", until="2026-11-17") == [
        "Mail 3",
        "Mail 2",
        "Mail 1",
    ]
    assert filtered(since="2026-11-18") == []
    bad = client.get(
        "/mail/messages", params={"since": "2026-11-18", "until": "2026-11-17"}
    )
    assert bad.status_code == 400
    assert client.get("/mail/messages", params={"category": "x"}).status_code == 400


def addressed(uid: int, sender: str, recipients: str, cc: str = "") -> ParsedMail:
    """
    Build a parsed message with explicit recipients

    Args:
        uid (int): UID (also orders dates)
        sender (str): sender address
        recipients (str): To header
        cc (str): Cc header
    Returns:
        ParsedMail: message
    """
    mail = parsed(uid, sender)
    mail.recipients = recipients
    mail.cc = cc
    return mail


def suggested(client: TestClient, search: str) -> list[str]:
    """
    Addresses suggested for a search

    Args:
        client (TestClient): client
        search (str): text typed
    Returns:
        list[str]: addresses, best first
    """
    response = client.get("/mail/addresses", params={"search": search})
    assert response.status_code == 200, response.text
    return [row["email"] for row in response.json()]


def test_address_suggestions_cover_senders_recipients_and_cc(
    client: TestClient,
) -> None:
    """
    Suggest senders, To and Cc addresses, frequent first, without own or automated ones

    Returns:
        None
    """
    seed(
        [
            addressed(1, "Alice@x.org", "me@x.org, Bob Martin <bob@y.org>"),
            addressed(2, "alice@x.org", "me@x.org", cc="Carol <carol@z.org>"),
            addressed(3, "noreply@x.org", "me@x.org"),
        ]
    )
    assert suggested(client, "") == ["alice@x.org", "carol@z.org", "bob@y.org"]
    assert suggested(client, "martin") == ["bob@y.org"]
    rows = client.get("/mail/addresses", params={"search": "bob"}).json()
    assert rows[0]["name"] == "Bob Martin"


def test_address_suggestions_skip_blocked_and_automated_senders(
    client: TestClient,
) -> None:
    """
    Hide blocked senders and senders of newsletters

    Returns:
        None
    """
    seed([parsed(1, "spam@x.org"), parsed(2, "promo@x.org", category="newsletter")])
    client.put("/mail/senders/spam@x.org", json={"flag": "blocked"})
    assert suggested(client, "") == []


class FakeSender:
    """Transport recording sent bodies, failing while `error` is set."""

    def __init__(self) -> None:
        """
        Start with nothing sent and no error

        Returns:
            None
        """
        self.sent: list[str] = []
        self.mails: list[OutgoingMail] = []
        self.error: str | None = None

    def send(self, mail: OutgoingMail, reply_to: object) -> None:
        """
        Record the body or fail like a refusing server

        Args:
            mail (OutgoingMail): outgoing message
            reply_to (object): replied message
        Returns:
            None
        Raises:
            MailServerError: while `error` is set
        """
        if self.error is not None:
            raise MailServerError(self.error)
        self.sent.append(mail.body)
        self.mails.append(mail)


@pytest.fixture
def sender(monkeypatch: pytest.MonkeyPatch) -> FakeSender:
    """
    Replace the mail transport and the post-send sync

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        FakeSender: transport recording sent bodies
    """
    fake = FakeSender()
    synced: list[str] = []
    monkeypatch.setattr(service, "transport_for", lambda link: fake)
    monkeypatch.setattr(service, "sync_account", synced.append)
    return fake


def queue_mail(client: TestClient, body: str = "Hi", quote: str = "") -> str:
    """
    Queue a message through the API

    Args:
        client (TestClient): client
        body (str): written text
        quote (str): quoted original
    Returns:
        str: Outbox id
    """
    payload = {"account_id": ACCOUNT_ID, "to": ["a@x.org"], "body": body}
    response = client.post("/mail/send", json={**payload, "quote": quote})
    assert response.status_code == 200, response.text
    assert response.json()["state"] == "queued"
    return str(response.json()["id"])


def test_send_appends_account_signature(client: TestClient, sender: FakeSender) -> None:
    """
    Add the sending account's signature between the written text and the quote

    Args:
        client (TestClient): client
        sender (FakeSender): fake transport
    Returns:
        None
    """
    with store.session_scope() as session:
        store.get_account(session, ACCOUNT_ID).signature = "Me\nACME"
    queue_mail(client, quote="> q")
    assert outbox.send_next() is True
    assert sender.sent == ["Hi\n\nMe\nACME\n\n> q"]


@pytest.mark.parametrize(("protocol", "expected"), [("ews", "Hi"), ("imap", "Hi\n\n> q")])
def test_reply_quotes_original_unless_exchange_does(
    client: TestClient, sender: FakeSender, protocol: str, expected: str
) -> None:
    """
    Drop the reply's own quote on Exchange, which appends the original itself

    Args:
        client (TestClient): client
        sender (FakeSender): fake transport
        protocol (str): account protocol
        expected (str): sent plain body
    Returns:
        None
    """
    seed([replace(parsed(1, "ann@x.org"), remote_id="AAMk=1")])
    with store.session_scope() as session:
        store.get_account(session, ACCOUNT_ID).protocol = protocol
        original_id = session.scalars(select(MailMessage.id)).one()
    payload = {"account_id": ACCOUNT_ID, "to": ["ann@x.org"], "body": "Hi"}
    payload |= {"quote": "> q", "reply_to_id": original_id}
    response = client.post("/mail/send", json=payload)
    assert response.status_code == 200, response.text
    assert outbox.send_next() is True
    assert sender.sent == [expected]


def test_forward_joins_the_original_conversation(
    client: TestClient, sender: FakeSender
) -> None:
    """
    Send a forward with the original's threading headers (same conversation)

    Args:
        client (TestClient): client
        sender (FakeSender): fake transport
    Returns:
        None
    """
    seed([replace(parsed(1, "ann@x.org"), thread_refs="<0@x>")])
    with store.session_scope() as session:
        original_id = session.scalars(select(MailMessage.id)).one()
    payload = {"account_id": ACCOUNT_ID, "to": ["bob@x.org"], "body": "FYI"}
    payload |= {"quote": "> q", "forward_of_id": original_id}
    response = client.post("/mail/send", json=payload)
    assert response.status_code == 200, response.text
    assert outbox.send_next() is True
    assert sender.mails[0].in_reply_to == "<1@x>"
    assert sender.mails[0].thread_refs == "<0@x>"
    assert sender.sent == ["FYI\n\n> q"]
    with store.session_scope() as session:
        assert store.get_message(session, original_id).is_read is False


def test_forward_of_deleted_message_is_sent_unthreaded(
    client: TestClient, sender: FakeSender
) -> None:
    """
    Still send a forward whose original was deleted meanwhile, without headers

    Args:
        client (TestClient): client
        sender (FakeSender): fake transport
    Returns:
        None
    """
    payload = {"account_id": ACCOUNT_ID, "to": ["bob@x.org"], "body": "FYI"}
    payload |= {"forward_of_id": "gone"}
    response = client.post("/mail/send", json=payload)
    assert response.status_code == 200, response.text
    assert outbox.send_next() is True
    assert sender.mails[0].in_reply_to is None


def test_send_passes_bcc_to_the_transport(
    client: TestClient, sender: FakeSender
) -> None:
    """
    Keep Bcc addresses through the Outbox up to the transport

    Args:
        client (TestClient): client
        sender (FakeSender): fake transport
    Returns:
        None
    """
    payload = {"account_id": ACCOUNT_ID, "to": ["a@x.org"], "bcc": ["b@x.org"]}
    response = client.post("/mail/send", json=payload)
    assert response.status_code == 200, response.text
    assert response.json()["bcc"] == ["b@x.org"]
    assert outbox.send_next() is True
    assert sender.mails[0].bcc == ["b@x.org"]


def test_send_rejects_invalid_bcc(client: TestClient) -> None:
    """
    Refuse a Bcc value that is not an address

    Args:
        client (TestClient): client
    Returns:
        None
    """
    payload = {"account_id": ACCOUNT_ID, "to": ["a@x.org"], "bcc": ["nobody"]}
    assert client.post("/mail/send", json=payload).status_code == 422


def test_outbox_holds_mail_until_sent(client: TestClient, sender: FakeSender) -> None:
    """
    List queued mail in the Outbox, oldest first, and drop it once sent

    Args:
        client (TestClient): client
        sender (FakeSender): fake transport
    Returns:
        None
    """
    queue_mail(client, body="first")
    queue_mail(client, body="second")
    assert [row["body"] for row in client.get("/mail/outbox").json()] == [
        "first",
        "second",
    ]
    assert outbox.send_next() is True
    assert [row["body"] for row in client.get("/mail/outbox").json()] == ["second"]
    assert outbox.send_next() is True
    assert outbox.send_next() is False
    assert client.get("/mail/outbox").json() == []
    assert sender.sent == ["first", "second"]


def test_failed_mail_stays_in_outbox_until_retried(
    client: TestClient, sender: FakeSender
) -> None:
    """
    Keep a refused message with its error; retry sends it, discard removes it

    Args:
        client (TestClient): client
        sender (FakeSender): fake transport
    Returns:
        None
    """
    outgoing_id = queue_mail(client)
    sender.error = "550 rejected"
    outbox.send_next()
    [row] = client.get("/mail/outbox").json()
    assert (row["state"], row["error"], row["attempts"]) == (
        "failed",
        "550 rejected",
        1,
    )
    assert outbox.send_next() is False
    sender.error = None
    assert client.post(f"/mail/outbox/{outgoing_id}/retry").json()["state"] == "queued"
    outbox.send_next()
    assert client.get("/mail/outbox").json() == []
    assert sender.sent == ["Hi"]
    assert client.delete(f"/mail/outbox/{outgoing_id}").status_code == 404


def test_interrupted_sending_is_queued_again(client: TestClient) -> None:
    """
    Queue again a message left "sending" (backend stopped mid-send); discard it

    Args:
        client (TestClient): client
    Returns:
        None
    """
    outgoing_id = queue_mail(client)
    assert outbox.claim_next() is not None
    assert client.delete(f"/mail/outbox/{outgoing_id}").status_code == 409
    assert outbox.requeue_interrupted() == 1
    assert client.delete(f"/mail/outbox/{outgoing_id}").status_code == 200
    assert client.get("/mail/outbox").json() == []


def save_draft(
    client: TestClient, draft_id: str | None = None, **fields: object
) -> dict[str, object]:
    """
    Save a draft through the API

    Args:
        client (TestClient): client
        draft_id (str | None): draft to overwrite, None creates one
        **fields (object): compose fields on top of the test account
    Returns:
        dict[str, object]: saved draft
    """
    payload = {"account_id": ACCOUNT_ID, **fields}
    response = (
        client.post("/mail/drafts", json=payload)
        if draft_id is None
        else client.put(f"/mail/drafts/{draft_id}", json=payload)
    )
    assert response.status_code == 200, response.text
    result: dict[str, object] = response.json()
    return result


def test_draft_keeps_incomplete_fields_and_updates_in_place(client: TestClient) -> None:
    """
    Save a draft with a half-typed address, overwrite it, list it once

    Args:
        client (TestClient): client
    Returns:
        None
    """
    draft = save_draft(client, to=["bob@"], subject="Plan", kind="reply", quote="> q")
    assert (draft["to"], draft["kind"], draft["quote"]) == (["bob@"], "reply", "> q")
    assert draft["bcc"] == []
    save_draft(
        client,
        str(draft["id"]),
        to=["bob@x.org"],
        bcc=["eve@x.org"],
        subject="Plan v2",
        kind="reply",
    )
    [row] = client.get("/mail/drafts").json()
    assert row["bcc"] == ["eve@x.org"]
    assert (row["id"], row["to"], row["subject"]) == (
        draft["id"],
        ["bob@x.org"],
        "Plan v2",
    )


def test_forward_draft_keeps_the_forwarded_message(client: TestClient) -> None:
    """
    Keep the forwarded message id in a forward draft (threading once sent)

    Args:
        client (TestClient): client
    Returns:
        None
    """
    draft = save_draft(client, kind="forward", forward_of_id="m1")
    assert (draft["kind"], draft["forward_of_id"]) == ("forward", "m1")


def test_drafts_list_last_edited_first_and_delete(client: TestClient) -> None:
    """
    Order drafts by last edit; delete trashes one, a second delete is 404

    Args:
        client (TestClient): client
    Returns:
        None
    """
    first = save_draft(client, subject="first")
    save_draft(client, subject="second")
    save_draft(client, str(first["id"]), subject="first edited")
    assert [row["subject"] for row in client.get("/mail/drafts").json()] == [
        "first edited",
        "second",
    ]
    assert client.delete(f"/mail/drafts/{first['id']}").status_code == 200
    assert client.delete(f"/mail/drafts/{first['id']}").status_code == 404
    assert [row["subject"] for row in client.get("/mail/drafts").json()] == ["second"]


def test_draft_rejects_unknown_account_kind_and_id(client: TestClient) -> None:
    """
    Refuse drafts for a missing account, an unknown kind or a missing draft

    Args:
        client (TestClient): client
    Returns:
        None
    """
    assert client.post("/mail/drafts", json={"account_id": "nope"}).status_code == 404
    unknown_kind = {"account_id": ACCOUNT_ID, "kind": "memo"}
    assert client.post("/mail/drafts", json=unknown_kind).status_code == 422
    missing = client.put("/mail/drafts/nope", json={"account_id": ACCOUNT_ID})
    assert missing.status_code == 404


def test_sending_a_draft_moves_it_to_outbox(client: TestClient) -> None:
    """
    Queue a message written in a draft: it leaves Drafts and enters the Outbox

    Args:
        client (TestClient): client
    Returns:
        None
    """
    draft = save_draft(client, to=["a@x.org"], body="Hi")
    payload = {"account_id": ACCOUNT_ID, "to": ["a@x.org"], "body": "Hi"}
    response = client.post("/mail/send", json={**payload, "draft_id": draft["id"]})
    assert response.status_code == 200, response.text
    assert client.get("/mail/drafts").json() == []
    assert [row["body"] for row in client.get("/mail/outbox").json()] == ["Hi"]


class FakeMailbox:
    """Transport serving one raw message, like a server holding the original."""

    def __init__(self, raw: bytes) -> None:
        """
        Hold the raw message served

        Args:
            raw (bytes): RFC 822 message
        Returns:
            None
        """
        self.raw = raw

    def fetch_raw(self, ref: object) -> bytes:
        """
        Return the held message whatever the reference

        Args:
            ref (object): message reference
        Returns:
            bytes: RFC 822 message
        """
        return self.raw


def stored_message_id() -> str:
    """
    Id of the only stored message

    Returns:
        str: message id
    """
    with store.session_scope() as session:
        return str(session.scalars(select(MailMessage.id)).one())


def test_attachment_download_serves_file_with_safe_headers(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Fetch the original from the server and serve one attachment as a sandboxed download

    Args:
        client (TestClient): client
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    mail = EmailMessage()
    mail["From"] = "a@x.org"
    mail.set_content("See attached")
    mail.add_attachment(
        b"\x89PNG data", maintype="image", subtype="png", filename="été.png"
    )
    seed([parsed(1, "a@x.org")])
    monkeypatch.setattr(
        service, "transport_for", lambda link: FakeMailbox(mail.as_bytes())
    )
    url = f"/mail/messages/{stored_message_id()}/attachments"
    response = client.get(f"{url}/0")
    assert response.status_code == 200, response.text
    assert response.content == b"\x89PNG data"
    assert response.headers["content-type"] == "image/png"
    assert (
        "filename*=UTF-8''%C3%A9t%C3%A9.png" in response.headers["content-disposition"]
    )
    assert response.headers["content-security-policy"] == "sandbox"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert client.get(f"{url}/1").status_code == 404
    assert client.get(f"{url}/-1").status_code == 422
    assert client.get("/mail/messages/nope/attachments/0").status_code == 404


def trash_contents(client: TestClient) -> tuple[list[str], list[str]]:
    """
    Subjects of the trashed messages and drafts

    Args:
        client (TestClient): client
    Returns:
        tuple[list[str], list[str]]: message subjects, draft subjects
    """
    response = client.get("/mail/trash")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["retention_days"] == trash.DEFAULT_RETENTION_DAYS
    return (
        [row["subject"] for row in body["messages"]],
        [row["subject"] for row in body["drafts"]],
    )


def test_deleted_mail_leaves_views_and_restores_in_one_call(client: TestClient) -> None:
    """
    Trash a message: gone from views and counts, listed in Trash, restored back

    Args:
        client (TestClient): client
    Returns:
        None
    """
    seed([parsed(1, "a@x.org"), parsed(2, "b@x.org")])
    message_id = stored_ids()["Mail 1"]
    assert client.delete(f"/mail/messages/{message_id}").status_code == 200
    assert subjects(client, "all") == ["Mail 2"]
    assert client.get("/mail/counts").json()["all"] == 1
    assert trash_contents(client) == (["Mail 1"], [])
    assert client.delete(f"/mail/messages/{message_id}").status_code == 404
    assert client.post(f"/mail/messages/{message_id}/restore").status_code == 200
    assert subjects(client, "all") == ["Mail 2", "Mail 1"]
    assert trash_contents(client) == ([], [])
    assert client.post(f"/mail/messages/{message_id}/restore").status_code == 404


def test_deleted_draft_goes_to_trash_and_restores(client: TestClient) -> None:
    """
    Trash a draft: out of Drafts, in Trash, back in Drafts after restore

    Args:
        client (TestClient): client
    Returns:
        None
    """
    draft = save_draft(client, subject="plan")
    assert client.delete(f"/mail/drafts/{draft['id']}").status_code == 200
    assert client.get("/mail/drafts").json() == []
    assert trash_contents(client) == ([], ["plan"])
    assert (
        client.put(
            f"/mail/drafts/{draft['id']}", json={"account_id": ACCOUNT_ID}
        ).status_code
        == 404
    )
    assert client.post(f"/mail/drafts/{draft['id']}/restore").status_code == 200
    assert [row["subject"] for row in client.get("/mail/drafts").json()] == ["plan"]


def age_trash(days: int) -> None:
    """
    Move every trash date back in time

    Args:
        days (int): days back
    """
    past = store.utc_now() - timedelta(days=days)
    with store.session_scope() as session:
        for message in session.scalars(select(MailMessage)):
            if message.trashed_at is not None:
                message.trashed_at = past
        for draft in session.scalars(select(MailDraft)):
            if draft.trashed_at is not None:
                draft.trashed_at = past


def test_trash_purges_after_retention_and_keeps_sync_cursor(
    client: TestClient,
) -> None:
    """
    Items older than the retention period are purged; the mail keeps a tombstone
    so its UID still counts and it is never fetched again

    Args:
        client (TestClient): client
    Returns:
        None
    """
    seed([parsed(1, "a@x.org"), parsed(2, "b@x.org")])
    old_id, recent_id = stored_ids()["Mail 2"], stored_ids()["Mail 1"]
    draft = save_draft(client, subject="old draft")
    client.delete(f"/mail/messages/{old_id}")
    client.delete(f"/mail/drafts/{draft['id']}")
    age_trash(trash.DEFAULT_RETENTION_DAYS + 1)
    client.delete(f"/mail/messages/{recent_id}")
    assert trash_contents(client) == (["Mail 1"], [])
    assert client.post(f"/mail/messages/{old_id}/restore").status_code == 404
    with store.session_scope() as session:
        assert store.last_uid(session, ACCOUNT_ID, "inbox") == 2
        purged = store.get_message(session, old_id)
        assert (purged.is_purged, purged.body_text, purged.subject) == (True, "", "")
    assert subjects(client, "all") == []


def test_empty_trash_purges_everything(client: TestClient) -> None:
    """
    Emptying the Trash removes every item at once

    Args:
        client (TestClient): client
    Returns:
        None
    """
    seed([parsed(1, "a@x.org")])
    client.delete(f"/mail/messages/{stored_ids()['Mail 1']}")
    draft = save_draft(client, subject="d")
    client.delete(f"/mail/drafts/{draft['id']}")
    assert client.delete("/mail/trash").json() == {"purged": 2}
    assert trash_contents(client) == ([], [])


def test_retention_setting_falls_back_on_bad_values(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Use the stored retention when valid, the default otherwise

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    for stored, expected in ((7, 7), (0, 30), ("7", 30), (True, 30), (None, 30)):
        monkeypatch.setattr(trash, "get_setting", lambda key, value=stored: value)
        assert trash.retention_days() == expected


def stored_ids() -> dict[str, str]:
    """
    Ids of the stored messages by subject

    Returns:
        dict[str, str]: subject → id
    """
    with store.session_scope() as session:
        rows = session.execute(select(MailMessage.subject, MailMessage.id))
        return {subject: message_id for subject, message_id in rows}


@pytest.fixture
def upload_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """
    Store uploaded attachments in a temporary folder

    Args:
        tmp_path (Path): pytest temporary folder
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        Path: upload folder
    """
    folder = tmp_path / "uploads"
    monkeypatch.setattr(uploads, "UPLOAD_DIR", folder)
    return folder


def upload(client: TestClient, name: str, data: bytes, content_type: str) -> str:
    """
    Upload an attachment through the API

    Args:
        client (TestClient): client
        name (str): file name
        data (bytes): content
        content_type (str): MIME type
    Returns:
        str: upload id
    """
    response = client.post("/mail/uploads", files={"file": (name, data, content_type)})
    assert response.status_code == 200, response.text
    return str(response.json()["id"])


def test_attachments_are_sent_then_removed(
    client: TestClient, sender: FakeSender, upload_dir: Path
) -> None:
    """
    Send uploaded files as attachments and delete them once sent

    Args:
        client (TestClient): client
        sender (FakeSender): fake transport
        upload_dir (Path): upload folder
    Returns:
        None
    """
    upload_id = upload(client, "../report.pdf", b"%PDF", "application/pdf")
    payload = {"account_id": ACCOUNT_ID, "to": ["a@x.org"], "body": "See file"}
    response = client.post(
        "/mail/send", json={**payload, "attachment_ids": [upload_id]}
    )
    assert response.status_code == 200, response.text
    assert outbox.send_next() is True
    files = sender.mails[0].attachments
    assert [(file.filename, file.content_type, file.data) for file in files] == [
        ("report.pdf", "application/pdf", b"%PDF")
    ]
    assert not (upload_dir / upload_id).exists()


def test_draft_keeps_its_attachments(client: TestClient, upload_dir: Path) -> None:
    """
    List a draft's attachments and keep them through the orphan purge

    Args:
        client (TestClient): client
        upload_dir (Path): upload folder
    Returns:
        None
    """
    kept = upload(client, "a.txt", b"a", "text/plain; charset=utf-8")
    orphan = upload(client, "b.txt", b"b", "bogus")
    draft = {"account_id": ACCOUNT_ID, "attachment_ids": [kept]}
    response = client.post("/mail/drafts", json=draft)
    assert response.status_code == 200, response.text
    assert response.json()["attachments"] == [
        {"id": kept, "filename": "a.txt", "content_type": "text/plain", "size": 1}
    ]
    later = store.utc_now() + uploads.ORPHAN_GRACE + timedelta(minutes=1)
    assert uploads.purge_orphans(later) == 1
    assert (upload_dir / kept).exists()
    assert not (upload_dir / orphan).exists()


def test_send_rejects_unknown_attachment(client: TestClient, upload_dir: Path) -> None:
    """
    Refuse to queue a message whose attachment is gone

    Args:
        client (TestClient): client
        upload_dir (Path): upload folder
    Returns:
        None
    """
    payload = {"account_id": ACCOUNT_ID, "to": ["a@x.org"], "attachment_ids": ["nope"]}
    assert client.post("/mail/send", json=payload).status_code == 404


def test_upload_above_limit_is_refused(
    client: TestClient, upload_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Answer 413 to a file above the size limit

    Args:
        client (TestClient): client
        upload_dir (Path): upload folder
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    monkeypatch.setattr(uploads, "MAX_UPLOAD_BYTES", 3)
    response = client.post("/mail/uploads", files={"file": ("x.bin", b"1234", "x/y")})
    assert response.status_code == 413


def test_forward_copies_original_attachments(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, upload_dir: Path
) -> None:
    """
    Store every attachment of the forwarded message as an upload, in order

    Args:
        client (TestClient): client
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
        upload_dir (Path): upload folder
    Returns:
        None
    """
    mail = EmailMessage()
    mail["From"] = "a@x.org"
    mail.set_content("Two files")
    mail.add_attachment(
        b"%PDF", maintype="application", subtype="pdf", filename="a.pdf"
    )
    mail.add_attachment(b"big!", maintype="text", subtype="plain", filename="b.txt")
    seed([parsed(1, "a@x.org")])
    monkeypatch.setattr(
        service, "transport_for", lambda link: FakeMailbox(mail.as_bytes())
    )
    monkeypatch.setattr(uploads, "MAX_UPLOAD_BYTES", 4)
    url = f"/mail/messages/{stored_message_id()}/forward-attachments"
    response = client.post(url)
    assert response.status_code == 200, response.text
    stored = response.json()
    assert [(row["filename"], row["size"]) for row in stored] == [
        ("a.pdf", 4),
        ("b.txt", 4),
    ]
    assert (upload_dir / stored[0]["id"]).read_bytes() == b"%PDF"
    assert client.post("/mail/messages/nope/forward-attachments").status_code == 404


def test_forward_skips_attachments_above_limit(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, upload_dir: Path
) -> None:
    """
    Leave out forwarded files above the upload limit instead of failing

    Args:
        client (TestClient): client
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
        upload_dir (Path): upload folder
    Returns:
        None
    """
    mail = EmailMessage()
    mail["From"] = "a@x.org"
    mail.set_content("Big file")
    mail.add_attachment(b"12345", maintype="text", subtype="plain", filename="big.txt")
    seed([parsed(1, "a@x.org")])
    monkeypatch.setattr(
        service, "transport_for", lambda link: FakeMailbox(mail.as_bytes())
    )
    monkeypatch.setattr(uploads, "MAX_UPLOAD_BYTES", 4)
    url = f"/mail/messages/{stored_message_id()}/forward-attachments"
    assert client.post(url).json() == []


def test_opening_old_mail_embeds_its_inline_images(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Repair a message stored with cid: images by embedding them from the original

    Args:
        client (TestClient): client
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    mail = EmailMessage()
    mail["From"] = "a@x.org"
    mail.set_content("Look")
    mail.add_alternative('<img src="cid:pic@x.org">', subtype="html")
    html_part = mail.get_body(preferencelist=("html",))
    assert html_part is not None
    html_part.add_related(b"GIF89a", "image", "gif", cid="<pic@x.org>")
    seed([parsed(1, "a@x.org")])
    message_id = stored_message_id()
    with store.session_scope() as session:
        store.get_message(session, message_id).body_html = '<img src="cid:pic@x.org">'
    monkeypatch.setattr(
        service, "transport_for", lambda link: FakeMailbox(mail.as_bytes())
    )
    body = client.get(f"/mail/messages/{message_id}").json()["body_html"]
    assert "data:image/gif;base64,R0lGODlh" in body


def test_unrepairable_inline_images_are_fetched_once(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Download the original once when its cid: image is missing (regression: every
    open of the message and of its thread fetched it from the server again)

    Args:
        client (TestClient): client
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    mail = EmailMessage()
    mail["From"] = "a@x.org"
    mail.set_content("Look")
    mail.add_alternative('<img src="cid:gone@x.org">', subtype="html")
    seed([parsed(1, "a@x.org")])
    message_id = stored_message_id()
    with store.session_scope() as session:
        store.get_message(session, message_id).body_html = '<img src="cid:gone@x.org">'
    fetches: list[object] = []

    def fetch(message: str) -> bytes:
        fetches.append(message)
        return mail.as_bytes()

    monkeypatch.setattr(service, "fetch_raw", fetch)
    for _ in range(2):
        assert client.get(f"/mail/messages/{message_id}").status_code == 200
        assert client.get(f"/mail/messages/{message_id}/thread").status_code == 200
    assert fetches == [message_id]


def test_large_sync_batch_is_inserted_in_chunks(factory: SessionFactory) -> None:
    """
    Split a batch of heavy messages into several INSERTs (regression: one INSERT
    of 200 HTML mails exceeded MariaDB max_allowed_packet and broke every sync)

    Args:
        factory (SessionFactory): database fixture
    """
    heavy_body = "x" * (store.MAX_INSERT_BYTES // 3)
    mails = [
        replace(parsed(uid, "a@x.org"), body_html=heavy_body) for uid in range(1, 6)
    ]
    inserts: list[str] = []

    def record(conn: object, cursor: object, statement: str, *args: object) -> None:
        if statement.startswith("INSERT INTO mail_message "):
            inserts.append(statement)

    engine = factory().get_bind()
    event.listen(engine, "before_cursor_execute", record)
    try:
        seed(mails)
    finally:
        event.remove(engine, "before_cursor_execute", record)
    assert len(inserts) == 3
    with store.session_scope() as session:
        assert session.query(MailMessage).count() == len(mails)


def test_thread_gathers_conversation_oldest_first(client: TestClient) -> None:
    """
    Return the opened message with its ancestors, replies and Sent answers

    Returns:
        None
    """
    question = parsed(1, "boss@x.org")
    answer = replace(parsed(2, "me@x.org"), thread_refs="<1@x>", mailbox="sent")
    answer.folder = "Sent"
    follow_up = replace(parsed(3, "boss@x.org"), thread_refs="<1@x> <2@x>")
    unrelated = parsed(4, "boss@x.org")
    seed([question, answer, follow_up, unrelated])
    rows = client.get("/mail/messages", params={"view": "all"}).json()
    opened = next(row["id"] for row in rows if row["subject"] == "Mail 1")
    response = client.get(f"/mail/messages/{opened}/thread")
    assert response.status_code == 200, response.text
    assert [mail["subject"] for mail in response.json()] == [
        "Mail 1",
        "Mail 2",
        "Mail 3",
    ]
    assert [mail["references"] for mail in response.json()] == [
        [],
        ["<1@x>"],
        ["<1@x>", "<2@x>"],
    ]
    assert client.get("/mail/messages/nope/thread").status_code == 404


def test_unlinked_message_is_its_own_thread(client: TestClient) -> None:
    """
    Return just the message when it has no Message-ID

    Returns:
        None
    """
    seed([replace(parsed(1, "boss@x.org"), message_id=None), parsed(2, "boss@x.org")])
    rows = client.get("/mail/messages", params={"view": "all"}).json()
    opened = next(row["id"] for row in rows if row["subject"] == "Mail 1")
    thread = client.get(f"/mail/messages/{opened}/thread").json()
    assert [mail["subject"] for mail in thread] == ["Mail 1"]


def test_list_counts_conversation_messages_and_people(client: TestClient) -> None:
    """
    Give each listed message the size of its conversation and its distinct senders

    Returns:
        None
    """
    question = parsed(1, "boss@x.org")
    answer = replace(parsed(2, "me@x.org"), thread_refs="<1@x>", mailbox="sent")
    answer.folder = "Sent"
    follow_up = replace(parsed(3, "boss@x.org"), thread_refs="<1@x> <2@x>")
    alone = parsed(4, "boss@x.org")
    seed([question, answer, follow_up, alone])
    rows = client.get("/mail/messages", params={"view": "all"}).json()
    sizes = {
        row["subject"]: (row["thread_count"], row["thread_participants"])
        for row in rows
    }
    assert sizes == {"Mail 4": (1, 1), "Mail 3": (3, 2), "Mail 1": (3, 2)}


def test_backfill_thread_roots_fills_old_messages(factory: SessionFactory) -> None:
    """
    Fill thread_root of messages stored before the column existed

    Returns:
        None
    """
    seed(
        [parsed(1, "boss@x.org"), replace(parsed(2, "boss@x.org"), thread_refs="<1@x>")]
    )
    with store.session_scope() as session:
        for message in session.scalars(select(MailMessage)):
            message.thread_root = None
        engine = session.get_bind()
    assert backfill_thread_roots(engine) == 2
    with store.session_scope() as session:
        roots = {m.subject: m.thread_root for m in session.scalars(select(MailMessage))}
    assert roots == {"Mail 1": "<1@x>", "Mail 2": "<1@x>"}


# MARK: bulk actions


def test_batch_changes_selected_messages_and_pushes_flags(client: TestClient) -> None:
    """
    Mark selected mail read locally, push only real changes per account, skip others

    Args:
        client (TestClient): client
    Returns:
        None
    """
    seed(
        [parsed(1, "a@x.org"), parsed(2, "b@x.org", is_read=True), parsed(3, "c@x.org")]
    )
    with store.session_scope() as session:
        ids = {m.uid: m.id for m in session.scalars(select(MailMessage))}
    pushed: list[batch.FlagPush] = []
    changed = batch.apply_batch([ids[1], ids[2], "missing"], "read", pushed.extend)
    assert changed == 2
    [push] = pushed
    assert (push.flag, push.enabled, [ref.uid for ref in push.refs]) == (
        "read",
        True,
        [1],
    )
    with store.session_scope() as session:
        assert session.get(MailMessage, ids[3]).is_read is False


def test_batch_api_pins_and_trashes(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Pin then trash selected mail through the API; unknown actions are refused

    Args:
        client (TestClient): client
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    monkeypatch.setattr(batch, "push_flags_later", lambda pushes: None)
    seed([parsed(1, "a@x.org"), parsed(2, "b@x.org")])
    with store.session_scope() as session:
        ids = [m.id for m in session.scalars(select(MailMessage))]
    response = client.post("/mail/messages/batch", json={"ids": ids, "action": "pin"})
    assert response.json() == {"changed": 2}
    assert subjects(client, "pinned") == ["Mail 2", "Mail 1"]
    client.post("/mail/messages/batch", json={"ids": ids[:1], "action": "trash"})
    assert subjects(client, "all") == ["Mail 2"]
    bad = client.post("/mail/messages/batch", json={"ids": ids, "action": "explode"})
    assert bad.status_code == 422


# MARK: send later


def test_scheduled_mail_waits_until_due_or_send_now(
    client: TestClient, sender: FakeSender
) -> None:
    """
    Hold a future-scheduled message, convert its offset to UTC, release it on send-now

    Args:
        client (TestClient): client
        sender (FakeSender): fake transport
    Returns:
        None
    """
    payload = {
        "account_id": ACCOUNT_ID,
        "to": ["a@x.org"],
        "body": "later",
        "send_at": "2999-01-01T09:00:00+02:00",
    }
    queued = client.post("/mail/send", json=payload).json()
    assert queued["send_at"] == "2999-01-01T07:00:00"
    assert outbox.send_next() is False
    response = client.post(f"/mail/outbox/{queued['id']}/send-now")
    assert response.json()["send_at"] is None
    assert outbox.send_next() is True
    assert sender.sent == ["later"]


def test_past_schedule_sends_right_away(client: TestClient, sender: FakeSender) -> None:
    """
    Send a message whose scheduled time has already passed

    Args:
        client (TestClient): client
        sender (FakeSender): fake transport
    Returns:
        None
    """
    payload = {"account_id": ACCOUNT_ID, "to": ["a@x.org"], "body": "due"}
    client.post("/mail/send", json={**payload, "send_at": "2020-01-01T00:00:00Z"})
    assert outbox.send_next() is True
    assert sender.sent == ["due"]


# MARK: unsubscribe


def raw_with_headers(headers: dict[str, str]) -> bytes:
    """
    Build raw message bytes carrying extra headers

    Args:
        headers (dict[str, str]): header name → value
    Returns:
        bytes: RFC 822 message
    """
    message = EmailMessage()
    message["From"] = "news@list.org"
    message["Subject"] = "Weekly"
    for name, value in headers.items():
        message[name] = value
    message.set_content("hello")
    return message.as_bytes()


def test_parse_options_reads_web_mailto_and_one_click() -> None:
    """
    Keep the first web link and mailto of List-Unsubscribe and detect one-click

    Returns:
        None
    """
    options = unsubscribe.parse_options(
        "<mailto:leave@list.org?subject=stop%20please>, <https://list.org/u/1>",
        "List-Unsubscribe=One-Click",
    )
    assert options.web_url == "https://list.org/u/1"
    assert options.mailto == unsubscribe.MailtoTarget(
        "leave@list.org", "stop please", ""
    )
    assert options.one_click is True
    assert unsubscribe.parse_options(None, None) == unsubscribe.UnsubscribeOptions(
        None, None, False
    )


def seed_raw(monkeypatch: pytest.MonkeyPatch, headers: dict[str, str]) -> str:
    """
    Store one newsletter whose server source carries the given headers

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
        headers (dict[str, str]): headers of the raw source
    Returns:
        str: message id
    """
    seed([parsed(1, "news@list.org", category="newsletter")])
    raw = raw_with_headers(headers)
    monkeypatch.setattr(service, "fetch_raw", lambda message_id: raw)
    with store.session_scope() as session:
        return str(session.scalars(select(MailMessage.id)).one())


def test_unsubscribe_prefers_one_click_post(
    factory: SessionFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    POST the one-click endpoint when the list supports RFC 8058

    Args:
        factory (SessionFactory): database fixture
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    message_id = seed_raw(
        monkeypatch,
        {
            "List-Unsubscribe": "<mailto:leave@list.org>, <https://list.org/u/1>",
            "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
        },
    )
    posted: list[str] = []
    result = unsubscribe.unsubscribe(message_id, posted.append)
    assert (result.method, posted) == ("one_click", ["https://list.org/u/1"])


def test_unsubscribe_by_mail_then_link(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Queue an unsubscribe mail when offered, else hand back the link to open

    Args:
        client (TestClient): client
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    message_id = seed_raw(
        monkeypatch, {"List-Unsubscribe": "<mailto:leave@list.org?subject=bye>"}
    )
    response = client.post(f"/mail/messages/{message_id}/unsubscribe")
    assert response.json() == {"method": "mailto", "url": None}
    [queued] = client.get("/mail/outbox").json()
    assert (queued["to"], queued["subject"]) == (["leave@list.org"], "bye")

    link_raw = raw_with_headers({"List-Unsubscribe": "<https://list.org/u/2>"})
    monkeypatch.setattr(service, "fetch_raw", lambda message_id: link_raw)
    response = client.post(f"/mail/messages/{message_id}/unsubscribe")
    assert response.json() == {"method": "link", "url": "https://list.org/u/2"}


def test_unsubscribe_without_header_is_refused(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Answer 422 when the message has no List-Unsubscribe header

    Args:
        client (TestClient): client
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    message_id = seed_raw(monkeypatch, {})
    response = client.post(f"/mail/messages/{message_id}/unsubscribe")
    assert response.status_code == 422


def test_one_click_refuses_private_hosts() -> None:
    """
    Never POST to loopback or plain-HTTP unsubscribe links (SSRF guard)

    Returns:
        None
    """
    assert unsubscribe.is_public_host("127.0.0.1") is False
    assert unsubscribe.is_public_host("10.0.0.5") is False
    with pytest.raises(unsubscribe.UnsubscribeFailedError):
        unsubscribe.post_one_click("https://127.0.0.1/unsubscribe")
    with pytest.raises(unsubscribe.UnsubscribeFailedError):
        unsubscribe.post_one_click("http://list.org/unsubscribe")


# MARK: folders


def test_sync_lists_folders_and_keeps_their_mail_out_of_views(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Store server folders with their mail, list it per folder only, follow removals

    Args:
        client (TestClient): client
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    inbox = [FetchedMail(1, make_raw("Hello", "x"), False, False, remote_id="h1")]
    archive = [
        FetchedMail(7, make_raw("Old invoice", "y"), True, False),
        FetchedMail(8, make_raw("Old quote", "z"), False, False),
    ]
    fake = FakeTransport(inbox, folders={"Archive": archive, "Projects/2026": []})
    monkeypatch.setattr(service, "transport_for", lambda link: fake)
    service.sync_account(ACCOUNT_ID)

    folders = client.get("/mail/folders").json()
    assert [(f["name"], f["total"], f["unread"]) for f in folders] == [
        ("Archive", 2, 1),
        ("Projects/2026", 0, 0),
    ]
    assert folders[1]["path"] == ["Projects", "2026"]
    listed = client.get(
        "/mail/messages", params={"view": "all", "folder": "Archive"}
    ).json()
    assert sorted(row["subject"] for row in listed) == ["Old invoice", "Old quote"]
    assert subjects(client, "all") == ["Hello"]
    assert "Old quote" not in subjects(client, "unread")

    service.sync_account(ACCOUNT_ID)
    assert client.get("/mail/folders").json()[0]["total"] == 2

    del fake.folders["Projects/2026"]
    service.sync_account(ACCOUNT_ID)
    assert len(client.get("/mail/folders").json()) == 2
    reloaded = client.post("/mail/folders/reload").json()
    assert reloaded == [{"account_id": ACCOUNT_ID, "folders": 1, "error": None}]
    assert [f["name"] for f in client.get("/mail/folders").json()] == ["Archive"]


def test_sync_fetches_stored_folders_without_listing_them(
    factory: SessionFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    List folders on the first sync only, then fetch the mail of the stored ones

    Args:
        factory (SessionFactory): database fixture
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    fake = FakeTransport([], folders={"Archive": []})
    monkeypatch.setattr(service, "transport_for", lambda link: fake)
    service.sync_account(ACCOUNT_ID)
    listings: list[str] = []
    monkeypatch.setattr(fake, "list_folders", lambda: listings.append("listed") or [])
    fake.folders["Archive"] = [FetchedMail(3, make_raw("Filed", "x"), True, False)]
    assert service.sync_account(ACCOUNT_ID).error is None
    assert listings == []
    with store.session_scope() as session:
        assert store.folder_names(session, ACCOUNT_ID) == {"Archive"}
        assert session.scalar(
            select(MailMessage.subject).where(MailMessage.folder == "Archive")
        ) == "Filed"


def test_folder_listing_failure_keeps_the_inbox_sync(
    factory: SessionFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Report a successful sync when only the folder listing fails

    Args:
        factory (SessionFactory): database fixture
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    fake = FakeTransport([FetchedMail(1, make_raw("Hi", "x"), False, False)])

    def refuse() -> list[str]:
        """
        Fail like a server refusing LIST

        Returns:
            list[str]: never
        Raises:
            MailServerError: always
        """
        raise MailServerError("LIST refused")

    monkeypatch.setattr(fake, "list_folders", refuse)
    monkeypatch.setattr(service, "transport_for", lambda link: fake)
    result = service.sync_account(ACCOUNT_ID)
    assert (result.fetched, result.error) == (1, None)


# MARK: move and folder rules


def post_rule(client: TestClient, old: dict[str, object]) -> Response:
    """
    Create a one-condition rule moving mail to a folder (short test form)

    Args:
        client (TestClient): client
        old (dict[str, object]): account_id, folder, pattern, field or kind ("ai")
    Returns:
        Response: API answer
    """
    condition: dict[str, object] = (
        {"type": "ai", "description": old["pattern"]}
        if old.get("kind") == "ai"
        else {
            "type": "regex",
            "field": old.get("field", "any"),
            "pattern": old["pattern"],
        }
    )
    rule = {
        "account_id": old["account_id"],
        "conditions": {"op": "all", "items": [condition]},
        "actions": [{"type": "move", "folder": old["folder"]}],
    }
    return client.post("/mail/rules", json=rule)


def synced_with_folders(
    monkeypatch: pytest.MonkeyPatch, inbox: list[FetchedMail]
) -> FakeTransport:
    """
    Sync an account owning the folders "Archive" and "News/Daily"

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
        inbox (list[FetchedMail]): inbox messages
    Returns:
        FakeTransport: transport used
    """
    fake = FakeTransport(inbox, folders={"Archive": [], "News/Daily": []})
    monkeypatch.setattr(service, "transport_for", lambda link: fake)
    monkeypatch.setattr(folders_module, "transport_for", lambda link: fake)
    # Inline routing: the sync already holds the account lock.
    monkeypatch.setattr(rules_module, "queue_routing", rules_module.route)
    service.sync_account(ACCOUNT_ID)
    return fake


def raw_from(sender: str, subject: str) -> bytes:
    """
    Build raw message bytes from a sender

    Args:
        sender (str): From address
        subject (str): subject
    Returns:
        bytes: RFC 822 message
    """
    message = EmailMessage()
    message["From"] = sender
    message["To"] = "me@x.org"
    message["Subject"] = subject
    message["Date"] = "Tue, 17 Nov 2026 09:30:00 +0000"
    message.set_content("body")
    return message.as_bytes()


def test_move_follows_the_server_uid_or_waits_for_refetch(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Move mail to a folder: new UID when the server tells, row dropped otherwise

    Args:
        client (TestClient): client
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    inbox = [
        FetchedMail(1, make_raw("Keep", "x"), False, False, remote_id="k"),
        FetchedMail(2, make_raw("Unknown uid", "y"), False, False, remote_id="u"),
    ]
    fake = synced_with_folders(monkeypatch, inbox)
    fake.copy_uids = {1: 40}
    ids = [
        row["id"] for row in client.get("/mail/messages", params={"view": "all"}).json()
    ]
    response = client.post(
        "/mail/messages/move", json={"ids": ids, "folder": "Archive"}
    )
    assert response.json() == {"moved": 2}
    [(moved_uids, target)] = fake.moves
    assert (sorted(moved_uids), target) == ([1, 2], "Archive")
    archived = client.get("/mail/messages", params={"folder": "Archive"}).json()
    assert [row["subject"] for row in archived] == ["Keep"]
    assert subjects(client, "all") == []


def test_move_raced_by_a_folder_sync_leaves_no_inbox_copy(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Drop the inbox row when a sync stored the moved mail in the target first

    Args:
        client (TestClient): client
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    raw = make_raw("Raced", "x")
    fake = synced_with_folders(monkeypatch, [FetchedMail(1, raw, False, False)])
    fake.copy_uids = {1: 40}
    fake.folders["Archive"] = [FetchedMail(40, raw, False, False)]
    service.sync_account(ACCOUNT_ID)
    [row] = client.get("/mail/messages", params={"view": "all"}).json()
    response = client.post(
        "/mail/messages/move", json={"ids": [row["id"]], "folder": "Archive"}
    )
    assert response.json() == {"moved": 1}
    assert subjects(client, "all") == []
    archived = client.get("/mail/messages", params={"folder": "Archive"}).json()
    assert [mail["subject"] for mail in archived] == ["Raced"]


def test_sync_skips_a_folder_uid_a_move_already_stored(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Fetch of a folder UID the move just stored (stale cursor) adds no duplicate

    Args:
        client (TestClient): client
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    raw = make_raw("Moved", "x")
    synced_with_folders(monkeypatch, [FetchedMail(1, raw, False, False)])
    folder_mail = replace(parse_message(raw, 40, "Archive"), mailbox="folder")
    with store.session_scope() as session:
        [row] = session.scalars(select(MailMessage)).all()
        row.folder, row.uid, row.mailbox = "Archive", 40, "folder"
    with store.session_scope() as session:
        assert store.save_messages(session, ACCOUNT_ID, [folder_mail]) == []
    archived = client.get("/mail/messages", params={"folder": "Archive"}).json()
    assert [mail["subject"] for mail in archived] == ["Moved"]


def test_move_to_unknown_folder_does_nothing(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Leave mail in place when the account has no such folder

    Args:
        client (TestClient): client
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    fake = synced_with_folders(
        monkeypatch, [FetchedMail(1, make_raw("Hi", "x"), False, False, remote_id="h")]
    )
    ids = [
        row["id"] for row in client.get("/mail/messages", params={"view": "all"}).json()
    ]
    response = client.post("/mail/messages/move", json={"ids": ids, "folder": "Nope"})
    assert response.json() == {"moved": 0}
    assert fake.moves == []


def test_rules_validate_regex_and_folder(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Refuse a broken regex or a folder the account does not have

    Args:
        client (TestClient): client
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    synced_with_folders(monkeypatch, [])
    rule = {"account_id": ACCOUNT_ID, "field": "from", "folder": "Archive"}
    assert post_rule(client, {**rule, "pattern": "("}).status_code == 422
    bad_folder = {**rule, "pattern": "x", "folder": "Nope"}
    assert post_rule(client, bad_folder).status_code == 422
    assert post_rule(client, {**rule, "pattern": "x"}).status_code == 200


def test_rules_route_new_mail_first_match_wins(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Move newly fetched mail with the first matching rule; reorder changes the winner

    Args:
        client (TestClient): client
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    fake = synced_with_folders(monkeypatch, [])
    base = {"account_id": ACCOUNT_ID, "field": "from"}
    news = post_rule(
        client, {**base, "pattern": r"@news\.org", "folder": "News/Daily"}
    ).json()
    archive = post_rule(
        client, {**base, "pattern": "daily", "folder": "Archive"}
    ).json()
    fake.boxes["inbox"] = [
        FetchedMail(
            1, raw_from("daily@news.org", "Today"), False, False, remote_id="a"
        ),
        FetchedMail(2, raw_from("ann@x.org", "Hello"), False, False, remote_id="b"),
    ]
    fake.copy_uids = {1: 9}
    service.sync_account(ACCOUNT_ID)
    assert fake.moves == [([1], "News/Daily")]
    assert subjects(client, "all") == ["Hello"]

    order = client.put("/mail/rules-order", json={"ids": [archive["id"], news["id"]]})
    folders = [rule["actions"][0]["folder"] for rule in order.json()]
    assert folders == ["Archive", "News/Daily"]


def test_apply_rules_moves_stored_inbox_mail(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Run the rules over mail received before the rule existed

    Args:
        client (TestClient): client
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    inbox = [FetchedMail(3, raw_from("bill@shop.org", "Invoice 12"), False, False, "i")]
    fake = synced_with_folders(monkeypatch, inbox)
    rule = {
        "account_id": ACCOUNT_ID,
        "field": "subject",
        "pattern": r"^invoice \d+",
        "folder": "Archive",
    }
    post_rule(client, rule)
    fake.copy_uids = {3: 5}
    assert client.post("/mail/rules/apply", json={}).json() == {"queued": 1}
    archived = client.get("/mail/messages", params={"folder": "Archive"}).json()
    assert [row["subject"] for row in archived] == ["Invoice 12"]


def test_find_copy_uid_reads_uidplus_answers() -> None:
    """
    Read the target UID from tagged or untagged COPYUID answers

    Returns:
        None
    """
    assert find_copy_uid([b"[COPYUID 1690000 12 345] Done"]) == 345
    assert find_copy_uid([b"Done", (b"x", b"[COPYUID 7 3:4 18:19]")]) == 18
    assert find_copy_uid([b"Moved", None]) is None


# MARK: AI folder routing


def test_ai_rule_routes_with_one_call_and_keeps_rule_order(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Ask the routing model once per mail with every AI rule; earlier rules still win

    Args:
        client (TestClient): client
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    fake = synced_with_folders(monkeypatch, [])
    prompts: list[str] = []

    def answer(prompt: str) -> str:
        """
        Match the second AI rule only

        Args:
            prompt (str): routing prompt
        Returns:
            str: JSON answer
        """
        prompts.append(prompt)
        return 'Sure: {"matches": [2, 9]}'

    monkeypatch.setattr(ai_routing, "ROUTING_LLM", answer)
    base = {"account_id": ACCOUNT_ID, "kind": "ai"}
    post_rule(client, {**base, "pattern": "Job offers", "folder": "Archive"})
    post_rule(client, {**base, "pattern": "Shop invoices", "folder": "News/Daily"})
    fake.boxes["inbox"] = [
        FetchedMail(1, raw_from("bill@shop.org", "Invoice"), False, False, "a")
    ]
    fake.copy_uids = {1: 3}
    service.sync_account(ACCOUNT_ID)
    assert fake.moves == [([1], "News/Daily")]
    [prompt] = prompts
    assert "1. Job offers" in prompt and "2. Shop invoices" in prompt
    assert "bill@shop.org" in prompt


def test_regex_rule_before_ai_rule_skips_the_ai_call(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Never call the routing model when an earlier regex rule already matched

    Args:
        client (TestClient): client
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    fake = synced_with_folders(monkeypatch, [])
    calls: list[str] = []
    monkeypatch.setattr(
        ai_routing, "ROUTING_LLM", lambda prompt: calls.append(prompt) or "{}"
    )
    regex = {
        "account_id": ACCOUNT_ID,
        "field": "from",
        "pattern": "shop",
        "folder": "Archive",
    }
    ai = {
        "account_id": ACCOUNT_ID,
        "kind": "ai",
        "pattern": "x",
        "folder": "News/Daily",
    }
    post_rule(client, regex)
    post_rule(client, ai)
    fake.boxes["inbox"] = [
        FetchedMail(1, raw_from("a@shop.org", "Hi"), False, False, "a")
    ]
    fake.copy_uids = {1: 4}
    service.sync_account(ACCOUNT_ID)
    assert (fake.moves, calls) == ([([1], "Archive")], [])


def test_ai_failure_leaves_mail_in_the_inbox(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Keep mail in place when the routing model fails or answers without JSON

    Args:
        client (TestClient): client
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    fake = synced_with_folders(monkeypatch, [])

    def broken(prompt: str) -> str:
        """
        Fail like an unreachable provider

        Args:
            prompt (str): routing prompt
        Returns:
            str: never
        Raises:
            MailAiError: always
        """
        raise MailAiError("down")

    monkeypatch.setattr(ai_routing, "ROUTING_LLM", broken)
    ai = {"account_id": ACCOUNT_ID, "kind": "ai", "pattern": "x", "folder": "Archive"}
    post_rule(client, ai)
    fake.boxes["inbox"] = [FetchedMail(1, raw_from("a@b.org", "Hi"), False, False, "a")]
    service.sync_account(ACCOUNT_ID)
    assert fake.moves == []
    assert subjects(client, "all") == ["Hi"]


def test_ai_condition_needs_a_description(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Refuse a blank AI description; an AI description is not parsed as a regex

    Args:
        client (TestClient): client
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    synced_with_folders(monkeypatch, [])
    rule = {"account_id": ACCOUNT_ID, "folder": "Archive", "kind": "ai"}
    assert post_rule(client, {**rule, "pattern": "  "}).status_code == 422
    saved = post_rule(client, {**rule, "pattern": "(not a regex"}).json()
    assert saved["conditions"]["items"][0]["type"] == "ai"


def test_parse_matches_drops_out_of_range_numbers() -> None:
    """
    Keep valid 1-based rule numbers as 0-based positions

    Returns:
        None
    """
    assert ai_routing.parse_matches('{"matches": [1, 3, 0, true, "2"]}', 3) == {0, 2}
    assert ai_routing.parse_matches('{"matches": "none"}', 3) == set()


def test_route_by_account_moves_outside_a_sync(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Route stored mail through the background path (account lock taken, then freed)

    Args:
        client (TestClient): client
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    inbox = [FetchedMail(1, raw_from("a@shop.org", "Hi"), False, False, "a")]
    fake = synced_with_folders(monkeypatch, inbox)
    rule = {
        "account_id": ACCOUNT_ID,
        "field": "from",
        "pattern": "shop",
        "folder": "Archive",
    }
    post_rule(client, rule)
    fake.copy_uids = {1: 2}
    ids = [
        row["id"] for row in client.get("/mail/messages", params={"view": "all"}).json()
    ]
    assert rules_module.route_by_account(ids) == set(ids)
    lock = rules_module.account_lock(ACCOUNT_ID)
    assert lock.acquire(blocking=False)
    lock.release()


# MARK: folder rename and delete


def test_rename_folder_moves_subfolders_mail_and_rules(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Rename a category: subfolders, their mail and rules follow; bad names refused

    Args:
        client (TestClient): client
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    daily = [FetchedMail(5, make_raw("Paper", "x"), False, False)]
    fake = FakeTransport([], folders={"News": [], "News/Daily": daily})
    renames: list[tuple[str, str]] = []
    fake.rename_folder = lambda old, new: renames.append((old, new))  # type: ignore[attr-defined]
    monkeypatch.setattr(service, "transport_for", lambda link: fake)
    monkeypatch.setattr(folders_module, "transport_for", lambda link: fake)
    service.sync_account(ACCOUNT_ID)
    rule = {"account_id": ACCOUNT_ID, "pattern": "x", "folder": "News/Daily"}
    post_rule(client, rule)

    body = {"account_id": ACCOUNT_ID, "name": "News", "new_name": "Press"}
    assert client.post("/mail/folders/rename", json=body).json() == {"name": "Press"}
    assert renames == [("News", "Press")]
    names = [f["name"] for f in client.get("/mail/folders").json()]
    assert names == ["Press", "Press/Daily"]
    moved = client.get("/mail/messages", params={"folder": "Press/Daily"}).json()
    assert [row["subject"] for row in moved] == ["Paper"]
    [renamed] = client.get("/mail/rules").json()
    assert renamed["actions"] == [{"type": "move", "folder": "Press/Daily"}]

    slash = {**body, "name": "Press", "new_name": "a/b"}
    assert client.post("/mail/folders/rename", json=slash).status_code == 422
    taken = {**body, "name": "Press/Daily", "new_name": "Daily"}
    assert client.post("/mail/folders/rename", json=taken).status_code == 422


def test_delete_folder_drops_subfolders_mail_and_rules(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Delete a category on the server, then its subfolders, stored mail and rules

    Args:
        client (TestClient): client
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    daily = [FetchedMail(5, make_raw("Paper", "x"), False, False)]
    fake = FakeTransport([], folders={"News": [], "News/Daily": daily, "Keep": []})
    deleted: list[str] = []
    fake.delete_folder = deleted.append  # type: ignore[attr-defined]
    monkeypatch.setattr(service, "transport_for", lambda link: fake)
    monkeypatch.setattr(folders_module, "transport_for", lambda link: fake)
    service.sync_account(ACCOUNT_ID)
    post_rule(
        client,
        {"account_id": ACCOUNT_ID, "pattern": "x", "folder": "News/Daily"},
    )
    response = client.post(
        "/mail/folders/delete", json={"account_id": ACCOUNT_ID, "name": "News"}
    )
    assert response.json() == {"deleted": 2}
    assert deleted == ["News"]
    assert [f["name"] for f in client.get("/mail/folders").json()] == ["Keep"]
    assert client.get("/mail/messages", params={"folder": "News/Daily"}).json() == []
    assert client.get("/mail/rules").json() == []
    missing = {"account_id": ACCOUNT_ID, "name": "Nope"}
    assert client.post("/mail/folders/delete", json=missing).status_code == 404


# MARK: rule conditions and actions


def facts(**overrides: object) -> rule_conditions.MailFacts:
    """
    Build mail facts for condition tests

    Args:
        **overrides (object): fields to change
    Returns:
        rule_conditions.MailFacts: facts
    """
    base: dict[str, object] = {
        "sender": "Ann <ann@shop.org>",
        "recipients": "me@x.org",
        "subject": "Invoice 12",
        "body": "Please pay",
        "attachments": ["bill.PDF"],
        "attachment_bytes": 300 * 1024,
        "headers": {"list-id": "<deals.shop.org>"},
        "received": datetime(2026, 11, 30, 22, 30),  # Monday 23:30 in Paris
        "sender_kinds": frozenset({"unknown", "first"}),
    }
    return rule_conditions.MailFacts(**{**base, **overrides})  # type: ignore[arg-type]


def test_condition_tree_all_any_and_not() -> None:
    """
    Combine conditions with all/any groups and negation

    Returns:
        None
    """
    pdf = {"type": "attachment", "kind": "pdf", "min_kb": 200}
    vip = {"type": "sender", "value": "vip"}
    listed = {"type": "header", "name": "List-Id", "pattern": r"shop\.org"}
    tree = {"op": "all", "items": [pdf, {"op": "any", "items": [vip, listed]}]}
    rule_conditions.validate(tree)
    assert rule_conditions.matches(tree, facts())
    assert not rule_conditions.matches(tree, facts(attachment_bytes=10))
    assert not rule_conditions.matches({**vip, "not": False}, facts())
    assert rule_conditions.matches({**vip, "not": True}, facts())
    assert not rule_conditions.matches(listed, facts(headers={}))


def test_time_window_uses_zone_days_and_crosses_midnight() -> None:
    """
    Match local weekdays and hours, windows ending after midnight included

    Returns:
        None
    """
    night = {
        "type": "time",
        "days": [0],
        "start": "22:00",
        "end": "07:00",
        "tz": "Europe/Paris",
    }
    rule_conditions.validate(night)
    assert rule_conditions.matches(night, facts())
    assert not rule_conditions.matches({**night, "days": [1]}, facts())
    office = {**night, "days": [], "start": "09:00", "end": "18:00"}
    assert not rule_conditions.matches(office, facts())


def test_condition_validation_rejects_bad_trees() -> None:
    """
    Refuse unknown types, bad regexes, bad clocks and too deep groups

    Returns:
        None
    """
    bad = [
        {"type": "magic"},
        {"type": "regex", "field": "from", "pattern": "("},
        {"type": "time", "days": [9], "start": "08:00", "end": "09:00"},
        {"type": "time", "start": "8h", "end": "09:00"},
        {"type": "header", "name": "X:Y", "pattern": "a"},
        {"op": "maybe", "items": [{"type": "sender", "value": "vip"}]},
        {"op": "all", "items": [{"type": "sender"}] * 21},
    ]
    for tree in bad:
        with pytest.raises(rule_conditions.InvalidRuleError):
            rule_conditions.validate(tree)
    deep: dict[str, object] = {"type": "sender", "value": "vip"}
    for _ in range(rule_conditions.MAX_DEPTH + 1):
        deep = {"op": "all", "items": [deep]}
    with pytest.raises(rule_conditions.InvalidRuleError):
        rule_conditions.validate(deep)


def test_ai_condition_accepts_long_description() -> None:
    """
    Accept AI descriptions past the short text cap, refuse past their own cap

    Returns:
        None
    """
    longest = "x" * rule_conditions.MAX_AI_DESCRIPTION_CHARS
    rule_conditions.validate({"type": "ai", "description": longest})
    with pytest.raises(rule_conditions.InvalidRuleError):
        rule_conditions.validate({"type": "ai", "description": longest + "x"})
    with pytest.raises(rule_conditions.InvalidRuleError):
        rule_conditions.validate(
            {"type": "regex", "field": "from", "pattern": "x" * 501}
        )


def rule_with(
    client: TestClient, actions: list[dict[str, object]], pattern: str = "shop"
) -> dict[str, object]:
    """
    Save a rule catching mail from a sender matching a regex

    Args:
        client (TestClient): client
        actions (list[dict[str, object]]): actions
        pattern (str): sender regex
    Returns:
        dict[str, object]: saved rule
    """
    condition = {"type": "regex", "field": "from", "pattern": pattern}
    body = {
        "account_id": ACCOUNT_ID,
        "name": "Shop",
        "conditions": {"op": "all", "items": [condition]},
        "actions": actions,
    }
    response = client.post("/mail/rules", json=body)
    assert response.status_code == 200, response.text
    return dict(response.json())


def test_actions_run_log_and_undo(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Forward, schedule the Trash and move; the log undoes all three

    Args:
        client (TestClient): client
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    fake = synced_with_folders(monkeypatch, [])
    monkeypatch.setattr(service, "all_attachments", lambda message_id: [])
    rule_with(
        client,
        [
            {"type": "forward", "to": "accountant@x.org"},
            {"type": "trash_after", "days": 7},
            {"type": "move", "folder": "Archive"},
        ],
    )
    fake.boxes["inbox"] = [
        FetchedMail(1, raw_from("a@shop.org", "Bill"), False, False, "a")
    ]
    # New UIDs on the server: Archive for the rule, INBOX again for the undo.
    fake.copy_uids = {1: 6, 6: 7}
    service.sync_account(ACCOUNT_ID)

    [queued] = client.get("/mail/outbox").json()
    assert (queued["to"], queued["subject"]) == (["accountant@x.org"], "Fwd: Bill")
    [entry] = client.get("/mail/rules/activity").json()
    by_rule = client.get("/mail/rules/activity", params={"rule_id": entry["rule_id"]})
    assert [row["id"] for row in by_rule.json()] == [entry["id"]]
    other = client.get("/mail/rules/activity", params={"rule_id": "nope"})
    assert other.json() == []
    assert [done["type"] for done in entry["done"]] == [
        "forward",
        "trash_after",
        "move",
    ]
    detail = client.get(f"/mail/messages/{entry['message_id']}").json()
    assert detail["rule_activity"]["rule_name"] == "Shop"
    with store.session_scope() as session:
        assert session.get(MailMessage, entry["message_id"]).trash_at is not None

    undone = client.post(f"/mail/rules/activity/{entry['id']}/undo").json()
    assert undone == {"problems": []}
    assert fake.moves[-1] == ([6], "INBOX")
    assert client.get("/mail/outbox").json() == []
    with store.session_scope() as session:
        assert session.get(MailMessage, entry["message_id"]).trash_at is None
    again = client.post(f"/mail/rules/activity/{entry['id']}/undo")
    assert again.status_code == 404


def test_auto_reply_once_per_sender_and_never_to_lists(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Auto-reply once per sender in the cooldown; never to list or robot mail

    Args:
        client (TestClient): client
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    fake = synced_with_folders(monkeypatch, [])
    rule_with(client, [{"type": "reply", "body": "Away until Monday."}], pattern=".")
    message = EmailMessage()
    message["From"] = "news@list.org"
    message["Subject"] = "Digest"
    message["List-Id"] = "<digest.list.org>"
    message.set_content("x")
    fake.boxes["inbox"] = [
        FetchedMail(1, raw_from("bob@x.org", "Q1"), False, False, "a"),
        FetchedMail(2, raw_from("bob@x.org", "Q2"), False, False, "b"),
        FetchedMail(3, message.as_bytes(), False, False, "c"),
    ]
    service.sync_account(ACCOUNT_ID)
    replies = client.get("/mail/outbox").json()
    assert [(item["to"], item["body"]) for item in replies] == [
        (["bob@x.org"], "Away until Monday.")
    ]


def test_ai_folder_pick_and_rule_test(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Let the model pick among folders; Test lists caught mail without acting

    Args:
        client (TestClient): client
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    inbox = [
        FetchedMail(1, raw_from("a@shop.org", "Daily deals"), False, False, "a"),
        FetchedMail(2, raw_from("ann@x.org", "Lunch?"), False, False, "b"),
    ]
    fake = synced_with_folders(monkeypatch, inbox)
    monkeypatch.setattr(ai_routing, "ROUTING_LLM", lambda prompt: '{"folder": 2}')
    condition = {"type": "regex", "field": "from", "pattern": "shop"}
    body = {
        "account_id": ACCOUNT_ID,
        "conditions": {"op": "all", "items": [condition]},
        "actions": [{"type": "ai_folder", "folders": []}],
    }
    caught = client.post("/mail/rules/test", json=body).json()
    assert [(row["subject"], row["folder_label"]) for row in caught] == [
        ("Daily deals", "News / Daily")
    ]
    assert fake.moves == []
    unknown = {**body, "actions": [{"type": "ai_folder", "folders": ["Nope"]}]}
    assert client.post("/mail/rules/test", json=unknown).status_code == 422


def test_rule_actions_validation(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Refuse empty action lists, two destinations, bad addresses and day counts

    Args:
        client (TestClient): client
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    synced_with_folders(monkeypatch, [])
    condition = {"type": "sender", "value": "first"}
    base = {"account_id": ACCOUNT_ID, "conditions": {"op": "all", "items": [condition]}}
    bad_lists = [
        [{"type": "trash_after", "days": 1}] * 7,
        [{"type": "move", "folder": "Archive"}, {"type": "ai_folder", "folders": []}],
        [{"type": "forward", "to": "nobody"}],
        [{"type": "trash_after", "days": 0}],
        [{"type": "reply", "body": " "}],
    ]
    for actions in bad_lists:
        response = client.post("/mail/rules", json={**base, "actions": actions})
        assert response.status_code == 422, actions


def test_trash_due_moves_scheduled_mail_to_the_trash(client: TestClient) -> None:
    """
    Trash mail whose rule-scheduled time has come, leave the others

    Args:
        client (TestClient): client
    Returns:
        None
    """
    seed([parsed(1, "a@x.org"), parsed(2, "b@x.org")])
    with store.session_scope() as session:
        rows = list(session.scalars(select(MailMessage).order_by(MailMessage.uid)))
        rows[0].trash_at = BASE_DATE
        rows[1].trash_at = BASE_DATE + timedelta(days=30)
    assert trash.trash_due(BASE_DATE + timedelta(days=1)) == 1
    assert subjects(client, "all") == ["Mail 2"]


def test_sync_stores_headers_and_attachment_size() -> None:
    """
    Keep the headers rules read (traces dropped) and the attachment size

    Returns:
        None
    """
    message = EmailMessage()
    message["From"] = "a@x.org"
    message["Received"] = "from relay"
    message["List-Id"] = "<team.x.org>"
    message.set_content("body")
    message.add_attachment(
        b"x" * 2048, maintype="application", subtype="pdf", filename="a.pdf"
    )
    mail = parse_message(message.as_bytes(), 1, "INBOX")
    assert mail.headers["list-id"] == "<team.x.org>"
    assert "received" not in mail.headers
    assert mail.attachment_bytes == 2048


def test_create_folder_top_level_and_nested(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Create folders with the parent's separator; refuse used or unusable names

    Args:
        client (TestClient): client
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    fake = synced_with_folders(monkeypatch, [])
    created: list[str] = []
    fake.create_folder = created.append  # type: ignore[attr-defined]
    nested = {"account_id": ACCOUNT_ID, "parent": "News", "name": "Weekly"}
    assert client.post("/mail/folders/create", json=nested).status_code == 404
    top = {"account_id": ACCOUNT_ID, "name": "Receipts"}
    assert client.post("/mail/folders/create", json=top).json() == {"name": "Receipts"}
    nested = {**nested, "parent": "Receipts", "name": "2026"}
    response = client.post("/mail/folders/create", json=nested)
    assert response.json() == {"name": "Receipts/2026"}
    assert created == ["Receipts", "Receipts/2026"]
    listed = {f["name"]: f["path"] for f in client.get("/mail/folders").json()}
    assert listed["Receipts/2026"] == ["Receipts", "2026"]
    for name in ("Archive", "a/b", " "):
        bad = {"account_id": ACCOUNT_ID, "name": name}
        assert client.post("/mail/folders/create", json=bad).status_code == 422, name


def test_sender_condition_lists_addresses() -> None:
    """
    Match a sender listed by address (any case); refuse empty or bad lists

    Returns:
        None
    """
    listed = {
        "type": "sender",
        "value": "listed",
        "emails": ["ANN@shop.org", "bob@x.org"],
    }
    rule_conditions.validate(listed)
    assert rule_conditions.matches(listed, facts(sender_email="ann@shop.org"))
    assert not rule_conditions.matches(listed, facts(sender_email="eve@shop.org"))
    for emails in ([], ["not an address"], "ann@shop.org"):
        with pytest.raises(rule_conditions.InvalidRuleError):
            rule_conditions.validate({**listed, "emails": emails})


def test_rule_runs_on_several_accounts(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    One rule covers several accounts: folders must exist in all, mail of each moves

    Args:
        client (TestClient): client
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    fake = synced_with_folders(monkeypatch, [])
    add_account("acc-2", [])
    with store.session_scope() as session:
        store.replace_folders(session, "acc-2", [ServerFolder("Archive", "/")])
    condition = {"type": "regex", "field": "from", "pattern": "shop"}
    rule = {
        "account_ids": [ACCOUNT_ID, "acc-2"],
        "conditions": {"op": "all", "items": [condition]},
        "actions": [{"type": "move", "folder": "Archive"}],
    }
    only_first = {**rule, "actions": [{"type": "move", "folder": "News/Daily"}]}
    assert client.post("/mail/rules", json=only_first).status_code == 422
    saved = client.post("/mail/rules", json=rule).json()
    assert saved["account_ids"] == [ACCOUNT_ID, "acc-2"]
    assert (
        client.post("/mail/rules", json={**rule, "account_ids": []}).status_code == 422
    )

    seed([parsed(1, "a@shop.org")])
    with store.session_scope() as session:
        store.save_messages(session, "acc-2", [parsed(9, "b@shop.org")])
    caught = client.post("/mail/rules/test", json=rule).json()
    assert sorted(row["sender_email"] for row in caught) == ["a@shop.org", "b@shop.org"]

    ids = [
        row["id"] for row in client.get("/mail/messages", params={"view": "all"}).json()
    ]
    fake.copy_uids = {1: 5, 9: 6}
    assert rules_module.route(ids) == set(ids)
    assert sorted(uids[0] for uids, _ in fake.moves) == [1, 9]


def test_folder_rename_drops_account_from_shared_rule(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Renaming a folder in one account removes that account from a multi-account rule

    Args:
        client (TestClient): client
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    fake = synced_with_folders(monkeypatch, [])
    fake.rename_folder = lambda old, new: None  # type: ignore[attr-defined]
    add_account("acc-2", [])
    with store.session_scope() as session:
        store.replace_folders(session, "acc-2", [ServerFolder("Archive", "/")])
    condition = {"type": "sender", "value": "first"}
    client.post(
        "/mail/rules",
        json={
            "account_ids": [ACCOUNT_ID, "acc-2"],
            "conditions": {"op": "all", "items": [condition]},
            "actions": [{"type": "move", "folder": "Archive"}],
        },
    )
    body = {"account_id": ACCOUNT_ID, "name": "Archive", "new_name": "Old"}
    client.post("/mail/folders/rename", json=body)
    [rule] = client.get("/mail/rules").json()
    assert rule["account_ids"] == ["acc-2"]
    assert rule["actions"] == [{"type": "move", "folder": "Archive"}]


def test_rule_without_conditions_auto_replies_to_every_mail(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    No condition = every new mail matches (e.g. an out-of-office auto-reply)

    Args:
        client (TestClient): client
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    assert rule_conditions.matches({"op": "any", "items": []}, facts())
    assert not rule_conditions.matches({"op": "all", "items": [], "not": True}, facts())
    fake = synced_with_folders(monkeypatch, [])
    rule = {
        "account_id": ACCOUNT_ID,
        "conditions": {"op": "all", "items": []},
        "actions": [{"type": "reply", "body": "Off until Monday."}],
    }
    assert client.post("/mail/rules", json=rule).status_code == 200
    fake.boxes["inbox"] = [
        FetchedMail(1, raw_from("ann@x.org", "Hi"), False, False, "a"),
        FetchedMail(2, raw_from("bob@y.org", "Q"), False, False, "b"),
    ]
    service.sync_account(ACCOUNT_ID)
    replied = sorted(item["to"][0] for item in client.get("/mail/outbox").json())
    assert replied == ["ann@x.org", "bob@y.org"]


def test_rule_without_actions_stops_the_rules_after_it(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    A matching rule with no action leaves the mail alone and skips later rules

    Args:
        client (TestClient): client
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    fake = synced_with_folders(monkeypatch, [])
    keep = {"type": "regex", "field": "from", "pattern": "boss"}
    client.post(
        "/mail/rules",
        json={
            "account_id": ACCOUNT_ID,
            "conditions": {"op": "all", "items": [keep]},
            "actions": [],
        },
    )
    client.post(
        "/mail/rules",
        json={
            "account_id": ACCOUNT_ID,
            "conditions": {"op": "all", "items": []},
            "actions": [{"type": "move", "folder": "Archive"}],
        },
    )
    fake.boxes["inbox"] = [
        FetchedMail(1, raw_from("boss@x.org", "Urgent"), False, False, "a"),
        FetchedMail(2, raw_from("news@y.org", "Deals"), False, False, "b"),
    ]
    fake.copy_uids = {2: 8}
    service.sync_account(ACCOUNT_ID)
    assert fake.moves == [([2], "Archive")]
    assert subjects(client, "all") == ["Urgent"]


def test_auto_reply_cooldown_and_signature(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Cooldown 0 answers every mail; the sent reply carries the account signature

    Args:
        client (TestClient): client
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    fake = synced_with_folders(monkeypatch, [])
    with store.session_scope() as session:
        store.get_account(session, ACCOUNT_ID).signature = "Chad\nACME"
    reply = {"type": "reply", "body": "Off today.", "cooldown_days": 0}
    rule = {
        "account_id": ACCOUNT_ID,
        "conditions": {"op": "all", "items": []},
        "actions": [reply],
    }
    bad = {**rule, "actions": [{**reply, "cooldown_days": -1}]}
    assert client.post("/mail/rules", json=bad).status_code == 422
    client.post("/mail/rules", json=rule)
    fake.boxes["inbox"] = [
        FetchedMail(1, raw_from("bob@x.org", "Q1"), False, False, "a"),
        FetchedMail(2, raw_from("bob@x.org", "Q2"), False, False, "b"),
    ]
    service.sync_account(ACCOUNT_ID)
    assert len(client.get("/mail/outbox").json()) == 2
    sender = FakeSender()
    monkeypatch.setattr(service, "transport_for", lambda link: sender)
    monkeypatch.setattr(service, "sync_account", lambda account_id: None)
    assert outbox.send_next() is True
    assert sender.sent[0] == "Off today.\n\nChad\nACME"


def listed(uid: int, headers: dict[str, str]) -> ParsedMail:
    """
    Build a parsed message carrying list headers

    Args:
        uid (int): UID (also orders dates)
        headers (dict[str, str]): lowercase header name → value
    Returns:
        ParsedMail: message
    """
    mail = parsed(uid, "someone@lists.x.org", category="newsletter")
    mail.headers = headers
    return mail


def detected(client: TestClient, addresses: list[str]) -> list[dict[str, str]]:
    """
    Mailing lists detected among recipients

    Args:
        client (TestClient): client
        addresses (list[str]): recipients
    Returns:
        list[dict[str, str]]: detected lists
    """
    response = client.post("/mail/mailing-lists", json={"addresses": addresses})
    assert response.status_code == 200, response.text
    return response.json()


def test_mailing_lists_detected_from_stored_headers(client: TestClient) -> None:
    """
    Recognize lists from List-Post, List-Id and Mailing-List headers, not people

    Returns:
        None
    """
    seed(
        [
            listed(1, {"list-post": "<mailto:dev@lists.x.org>"}),
            listed(2, {"list-id": '"Board members" <board.y.org>'}),
            listed(3, {"mailing-list": "list group@z.org; contact group+owners@z.org"}),
        ]
    )
    rows = detected(
        client,
        ["Dev <DEV@lists.x.org>", "bob@x.org", "board@y.org", "group@z.org"],
    )
    assert rows == [
        {"email": "dev@lists.x.org", "name": "", "reason": "list-post"},
        {"email": "board@y.org", "name": "Board members", "reason": "list-id"},
        {"email": "group@z.org", "name": "", "reason": "mailing-list"},
    ]


def test_mailing_lists_detected_from_list_like_names(client: TestClient) -> None:
    """
    Flag list-like local parts (all@, diffusion@, foo-l@) without stored mail

    Returns:
        None
    """
    rows = detected(
        client, ["all@x.org", "diffusion@x.org", "chimie-l@univ.fr", "alice@x.org"]
    )
    assert [row["email"] for row in rows] == [
        "all@x.org",
        "diffusion@x.org",
        "chimie-l@univ.fr",
    ]
    assert {row["reason"] for row in rows} == {"name"}
    assert detected(client, []) == []
