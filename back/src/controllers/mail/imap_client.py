"""Minimal IMAP access: log in, fetch new messages, push read/flag state."""

import imaplib
import logging
import re
import ssl
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass

IMAP_SSL_PORT = 993
TIMEOUT_SECONDS = 30
FETCH_CHUNK = 25
SEEN_FLAG = "\\Seen"
FLAGGED_FLAG = "\\Flagged"

UID_PATTERN = re.compile(rb"UID (\d+)")
FLAGS_PATTERN = re.compile(rb"FLAGS \(([^)]*)\)")
SENT_FLAG = b"\\Sent"
SENT_NAMES = (
    "sent",
    "sent items",
    "sent messages",
    "sent mail",
    "inbox.sent",
    "inbox/sent",
    "[gmail]/sent mail",
)
# Folders never offered: not selectable, or Gmail virtual views duplicating other mail.
SKIPPED_FOLDER_FLAGS = (
    b"\\noselect",
    b"\\nonexistent",
    b"\\all",
    b"\\flagged",
    b"\\important",
)
INBOX_NAME = "inbox"
DELETED_FLAG = "\\Deleted"
UNDELETED_CRITERION = "UNDELETED"
# UIDPLUS answer naming the new UID(s) of copied/moved mail: [COPYUID validity src dst].
COPYUID_PATTERN = re.compile(rb"COPYUID \d+ \S+ (\d+)")
# COPYUID data imaplib files apart (untagged_responses["COPYUID"]): "validity src dst".
COPYUID_DATA = re.compile(rb"^\s*\d+ \S+ (\d+)")
MESSAGE_ID_HEADER = re.compile(rb"Message-ID:\s*(<[^<>\s]+>)", re.IGNORECASE)
LIST_PATTERN = re.compile(
    rb'^\((?P<flags>[^)]*)\) (?:"(?P<delimiter>[^"]*)"|NIL) (?P<name>.+)$'
)

FetchPart = bytes | tuple[bytes, bytes] | None

logger = logging.getLogger(__name__)


class MailServerError(Exception):
    """IMAP or SMTP server refused or could not be reached."""


@dataclass(frozen=True)
class ServerLogin:
    """Host, port and credentials of a mail server."""

    host: str
    port: int
    username: str
    password: str


@dataclass(frozen=True)
class FetchedMail:
    """Raw message and server flags."""

    uid: int
    raw: bytes
    is_read: bool
    is_flagged: bool
    remote_id: str | None = None


def _quote(value: str) -> str:
    """
    Quote a string argument (folder, username) for IMAP commands

    Args:
        value (str): raw value
    Returns:
        str: quoted value, backslashes and quotes escaped
    """
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _connect(login: ServerLogin) -> imaplib.IMAP4:
    """
    Open an IMAP connection (implicit SSL on 993, STARTTLS otherwise)

    Args:
        login (ServerLogin): server
    Returns:
        imaplib.IMAP4: logged-in connection
    """
    context = ssl.create_default_context()
    if login.port == IMAP_SSL_PORT:
        connection: imaplib.IMAP4 = imaplib.IMAP4_SSL(
            login.host, login.port, ssl_context=context, timeout=TIMEOUT_SECONDS
        )
    else:
        connection = imaplib.IMAP4(login.host, login.port, timeout=TIMEOUT_SECONDS)
        connection.starttls(ssl_context=context)
    # imaplib quotes the password but sends the user raw: quote it (spaces, quotes).
    connection.login(_quote(login.username), login.password)
    # Many servers (Dovecot...) announce MOVE and UIDPLUS only once logged in: with the
    # pre-login list, moves fell back to COPY and left the original in the source.
    _refresh_capabilities(connection)
    return connection


def _refresh_capabilities(connection: imaplib.IMAP4) -> None:
    """
    Re-read the server capabilities once logged in (imaplib keeps the pre-login list)

    Args:
        connection (imaplib.IMAP4): logged-in connection
    """
    try:
        status, data = connection.capability()
    except imaplib.IMAP4.error as error:
        logger.debug("CAPABILITY refused: %s", error)
        return
    last = data[-1] if status == "OK" and data else None
    if isinstance(last, bytes):
        connection.capabilities = tuple(last.decode(errors="replace").upper().split())


@contextmanager
def imap_session(login: ServerLogin) -> Iterator[imaplib.IMAP4]:
    """
    Log in to an IMAP server for the duration of a block

    Args:
        login (ServerLogin): server
    Returns:
        Iterator[imaplib.IMAP4]: logged-in connection
    Raises:
        MailServerError: when the server cannot be reached or refuses the login
    """
    try:
        connection = _connect(login)
    except (imaplib.IMAP4.error, OSError) as error:
        raise MailServerError(f"IMAP {login.host}: {error}") from error
    try:
        yield connection
    except (imaplib.IMAP4.error, OSError) as error:
        raise MailServerError(f"IMAP {login.host}: {error}") from error
    finally:
        try:
            connection.logout()
        except (imaplib.IMAP4.error, OSError) as error:
            logger.debug("IMAP logout failed: %s", error)


def _new_uids(connection: imaplib.IMAP4, last_uid: int, limit: int) -> list[int]:
    """
    List UIDs above last_uid in the selected folder (newest `limit` only, never \\Deleted)

    Args:
        connection (imaplib.IMAP4): connection with a selected folder
        last_uid (int): highest UID already stored (0 = none)
        limit (int): maximum UIDs returned
    Returns:
        list[int]: ascending UIDs
    """
    criteria = f"UID {last_uid + 1}:*" if last_uid else "ALL"
    # A COPY fallback move leaves the original flagged \Deleted until an expunge.
    _, data = connection.uid("SEARCH", criteria, UNDELETED_CRITERION)
    uids = sorted(int(value) for value in (data[0] or b"").split())
    return [uid for uid in uids if uid > last_uid][-limit:]


def parse_fetch(data: Sequence[FetchPart]) -> list[FetchedMail]:
    """
    Read a `UID FETCH (UID FLAGS BODY.PEEK[])` answer

    Args:
        data (Sequence[FetchPart]): imaplib response items
    Returns:
        list[FetchedMail]: messages
    """
    mails: list[FetchedMail] = []
    for item in data:
        if not isinstance(item, tuple):
            continue
        meta, raw = item
        uid_match = UID_PATTERN.search(meta)
        if uid_match is None:
            continue
        flags_match = FLAGS_PATTERN.search(meta)
        flags = flags_match.group(1).decode(errors="replace") if flags_match else ""
        mails.append(
            FetchedMail(
                uid=int(uid_match.group(1)),
                raw=raw,
                is_read=SEEN_FLAG in flags,
                is_flagged=FLAGGED_FLAG in flags,
            )
        )
    return mails


def fetch_new(
    connection: imaplib.IMAP4, folder: str, last_uid: int, limit: int
) -> list[FetchedMail]:
    """
    Fetch messages newer than last_uid without marking them read

    Args:
        connection (imaplib.IMAP4): logged-in connection
        folder (str): folder
        last_uid (int): highest UID already stored
        limit (int): maximum messages fetched
    Returns:
        list[FetchedMail]: messages
    Raises:
        MailServerError: when the folder cannot be opened
    """
    status, _ = connection.select(_quote(folder), readonly=True)
    if status != "OK":
        raise MailServerError(f"Cannot open folder {folder}.")
    uids = _new_uids(connection, last_uid, limit)
    mails: list[FetchedMail] = []
    for start in range(0, len(uids), FETCH_CHUNK):
        chunk = ",".join(str(uid) for uid in uids[start : start + FETCH_CHUNK])
        _, data = connection.uid("FETCH", chunk, "(UID FLAGS BODY.PEEK[])")
        mails.extend(parse_fetch(data))
    return mails


@dataclass(frozen=True)
class ServerFolder:
    """Folder offered besides the inbox and Sent, with its hierarchy separator."""

    name: str
    # Separator of parent/child levels in the name ("/", "."), None = flat.
    delimiter: str | None = None

    def path(self) -> list[str]:
        """
        Split the name into its hierarchy levels

        Returns:
            list[str]: levels, e.g. ["Projects", "ACME"]
        """
        if not self.delimiter:
            return [self.name]
        return [part for part in self.name.split(self.delimiter) if part]


def _delimiters(data: Sequence[FetchPart]) -> dict[str, str | None]:
    """
    Read the hierarchy separator of each listed folder

    Args:
        data (Sequence[FetchPart]): imaplib LIST response items
    Returns:
        dict[str, str | None]: unquoted name → separator
    """
    found: dict[str, str | None] = {}
    for line in data:
        match = LIST_PATTERN.match(line) if isinstance(line, bytes) else None
        if match is None:
            continue
        raw = match.group("delimiter")
        found[_unquote(match.group("name"))] = raw.decode() if raw else None
    return found


def _unquote(raw: bytes) -> str:
    """
    Decode a LIST folder name, removing its quotes

    Args:
        raw (bytes): name as listed
    Returns:
        str: folder name
    """
    name = raw.decode(errors="replace").strip()
    if name.startswith('"') and name.endswith('"'):
        name = name[1:-1].replace('\\"', '"').replace("\\\\", "\\")
    return name


def _list_entries(data: Sequence[FetchPart]) -> list[tuple[bytes, str]]:
    """
    Read a LIST answer into (flags, folder name) pairs (literal names are skipped)

    Args:
        data (Sequence[FetchPart]): imaplib LIST response items
    Returns:
        list[tuple[bytes, str]]: flags and unquoted names
    """
    entries: list[tuple[bytes, str]] = []
    for line in data:
        match = LIST_PATTERN.match(line) if isinstance(line, bytes) else None
        if match is None:
            continue
        entries.append((match.group("flags"), _unquote(match.group("name"))))
    return entries


def pick_sent_folder(data: Sequence[FetchPart]) -> str | None:
    """
    Find the Sent folder: special-use \\Sent flag first, then common names

    Args:
        data (Sequence[FetchPart]): imaplib LIST response items
    Returns:
        str | None: folder name, None when there is none
    """
    entries = _list_entries(data)
    flagged = next(
        (name for flags, name in entries if SENT_FLAG in flags.split()), None
    )
    if flagged is not None:
        return flagged
    by_name = {name.lower(): name for _, name in entries}
    return next((by_name[name] for name in SENT_NAMES if name in by_name), None)


def pick_extra_folders(data: Sequence[FetchPart]) -> list[ServerFolder]:
    """
    List the folders besides the inbox and Sent (unselectable and virtual ones skipped)

    Args:
        data (Sequence[FetchPart]): imaplib LIST response items
    Returns:
        list[ServerFolder]: folders with their separator, in server order
    """
    sent = pick_sent_folder(data)
    delimiters = _delimiters(data)
    folders: list[ServerFolder] = []
    for flags, name in _list_entries(data):
        lowered = {flag.lower() for flag in flags.split()}
        if name.lower() == INBOX_NAME or name == sent:
            continue
        if any(flag in lowered for flag in SKIPPED_FOLDER_FLAGS):
            continue
        folders.append(ServerFolder(name, delimiters.get(name)))
    return folders


def list_extra_folders(connection: imaplib.IMAP4) -> list[ServerFolder]:
    """
    Ask the server for its folders besides the inbox and Sent

    Args:
        connection (imaplib.IMAP4): logged-in connection
    Returns:
        list[ServerFolder]: folders with their separator
    """
    _, data = connection.list()
    return pick_extra_folders(data)


def find_sent_folder(connection: imaplib.IMAP4) -> str | None:
    """
    Ask the server for its Sent folder

    Args:
        connection (imaplib.IMAP4): logged-in connection
    Returns:
        str | None: folder name, None when there is none
    """
    _, data = connection.list()
    return pick_sent_folder(data)


def append_sent(login: ServerLogin, raw: bytes) -> str | None:
    """
    Copy a sent message into the Sent folder, marked read (best effort)

    Args:
        login (ServerLogin): IMAP server
        raw (bytes): RFC 822 message
    Returns:
        str | None: error message, None on success
    """
    try:
        with imap_session(login) as connection:
            folder = find_sent_folder(connection)
            if folder is None:
                return "No Sent folder on the server."
            connection.append(_quote(folder), SEEN_FLAG, None, raw)
    except MailServerError as error:
        logger.warning("Copy to Sent failed: %s", error)
        return str(error)
    return None


def store_flag(
    login: ServerLogin, folder: str, uid: int, flag: str, enabled: bool
) -> str | None:
    """
    Set or clear a flag of one message on the server (best effort)

    Args:
        login (ServerLogin): server
        folder (str): folder
        uid (int): message UID
        flag (str): IMAP flag (\\Seen, \\Flagged)
        enabled (bool): set when True, clear otherwise
    Returns:
        str | None: error message, None on success
    """
    try:
        with imap_session(login) as connection:
            connection.select(_quote(folder))
            connection.uid(
                "STORE", str(uid), "+FLAGS" if enabled else "-FLAGS", f"({flag})"
            )
    except MailServerError as error:
        logger.warning("Flag sync failed: %s", error)
        return str(error)
    return None


def fetch_message(login: ServerLogin, folder: str, uid: int) -> bytes:
    """
    Fetch the raw bytes of one message without marking it read

    Args:
        login (ServerLogin): server
        folder (str): folder
        uid (int): message UID
    Returns:
        bytes: RFC 822 message
    Raises:
        MailServerError: when the folder cannot be opened or the message is gone
    """
    with imap_session(login) as connection:
        status, _ = connection.select(_quote(folder), readonly=True)
        if status != "OK":
            raise MailServerError(f"Cannot open folder {folder}.")
        _, data = connection.uid("FETCH", str(uid), "(UID FLAGS BODY.PEEK[])")
    mails = parse_fetch(data)
    if not mails:
        raise MailServerError(f"Message {uid} is no longer in {folder}.")
    return mails[0].raw


def find_copy_uid(responses: Sequence[object]) -> int | None:
    """
    Read the new UID from a COPYUID answer (UIDPLUS servers)

    Args:
        responses (Sequence[object]): tagged and untagged response items
    Returns:
        int | None: UID in the target folder, None when the server did not say
    """
    for item in responses:
        parts = item if isinstance(item, tuple) else (item,)
        for part in parts:
            match = COPYUID_PATTERN.search(part) if isinstance(part, bytes) else None
            if match is not None:
                return int(match.group(1))
    return None


def find_code_uid(codes: Sequence[object]) -> int | None:
    """
    Read the new UID from COPYUID response codes imaplib filed apart

    Args:
        codes (Sequence[object]): untagged_responses["COPYUID"] items ("validity src dst")
    Returns:
        int | None: first UID in the target folder, None when absent
    """
    for code in codes:
        match = COPYUID_DATA.match(code) if isinstance(code, bytes) else None
        if match is not None:
            return int(match.group(1))
    return None


def _message_id_of(connection: imaplib.IMAP4, uid: int) -> str | None:
    """
    Read the Message-ID header of a message of the selected folder

    Args:
        connection (imaplib.IMAP4): connection with a folder selected
        uid (int): message UID
    Returns:
        str | None: Message-ID with angle brackets, None when absent
    """
    _, data = connection.uid(
        "FETCH", str(uid), "(BODY.PEEK[HEADER.FIELDS (MESSAGE-ID)])"
    )
    for item in data:
        parts = item if isinstance(item, tuple) else (item,)
        for part in parts:
            match = MESSAGE_ID_HEADER.search(part) if isinstance(part, bytes) else None
            if match is not None:
                return match.group(1).decode(errors="replace")
    return None


def _find_by_message_id(
    connection: imaplib.IMAP4, target: str, message_ids: dict[int, str]
) -> dict[int, int]:
    """
    Find moved messages in the target folder by Message-ID (servers without COPYUID)

    Args:
        connection (imaplib.IMAP4): logged-in connection (the target gets selected)
        target (str): target folder
        message_ids (dict[int, str]): source UID → Message-ID
    Returns:
        dict[int, int]: source UID → UID in the target, for the messages found
    """
    found: dict[int, int] = {}
    if not message_ids:
        return found
    status, _ = connection.select(_quote(target), readonly=True)
    if status != "OK":
        return found
    for uid, message_id in message_ids.items():
        _, data = connection.uid("SEARCH", "HEADER", "Message-ID", _quote(message_id))
        uids = [int(value) for value in (data[0] or b"").split()] if data else []
        if uids:
            found[uid] = max(uids)
    return found


def _move_one(connection: imaplib.IMAP4, uid: int, target: str) -> int | None:
    """
    Move one message of the selected folder: MOVE, else COPY then delete it

    Args:
        connection (imaplib.IMAP4): connection with the source folder selected read-write
        uid (int): message UID
        target (str): target folder
    Returns:
        int | None: UID in the target folder when the server tells it
    Raises:
        MailServerError: when the server refuses
    """
    capabilities = {cap.upper() for cap in connection.capabilities}
    command = "MOVE" if "MOVE" in capabilities else "COPY"
    status, data = connection.uid(command, str(uid), _quote(target))
    if status != "OK":
        raise MailServerError(f"{command} to {target} refused: {data!r}")
    untagged = connection.untagged_responses.pop("OK", [])
    codes = connection.untagged_responses.pop("COPYUID", [])
    new_uid = find_copy_uid([*data, *untagged]) or find_code_uid(codes)
    if command == "COPY":
        connection.uid("STORE", str(uid), "+FLAGS", f"({DELETED_FLAG})")
        if "UIDPLUS" in capabilities:
            connection.uid("EXPUNGE", str(uid))
    return new_uid


def move_messages(
    login: ServerLogin, folder: str, uids: Sequence[int], target: str
) -> dict[int, int | None]:
    """
    Move messages of one folder into another, in one session

    Args:
        login (ServerLogin): server
        folder (str): source folder
        uids (Sequence[int]): message UIDs
        target (str): target folder
    Returns:
        dict[int, int | None]: moved UID → UID in the target (None = unknown)
    Raises:
        MailServerError: when the source folder cannot be opened
    """
    moved: dict[int, int | None] = {}
    lookups: dict[int, str] = {}
    with imap_session(login) as connection:
        status, _ = connection.select(_quote(folder))
        if status != "OK":
            raise MailServerError(f"Cannot open folder {folder}.")
        for uid in uids:
            try:
                message_id = _message_id_of(connection, uid)
                moved[uid] = _move_one(connection, uid, target)
            except (MailServerError, imaplib.IMAP4.error) as error:
                logger.warning("Mail %s of %s not moved: %s", uid, folder, error)
                continue
            if moved[uid] is None and message_id is not None:
                lookups[uid] = message_id
        moved.update(_find_by_message_id(connection, target, lookups))
    return moved


def _folder_command(login: ServerLogin, command: str, *names: str) -> None:
    """
    Run a folder command (RENAME, DELETE) and require an OK answer

    Args:
        login (ServerLogin): server
        command (str): imaplib method name (rename, delete)
        *names (str): folder names
    Raises:
        MailServerError: when the server refuses or fails
    """
    with imap_session(login) as connection:
        status, data = getattr(connection, command)(*(_quote(name) for name in names))
    if status != "OK":
        raise MailServerError(f"{command.upper()} refused: {data!r}")


def create_folder(login: ServerLogin, name: str) -> None:
    """
    Create a folder and subscribe to it (other mail apps then show it)

    Args:
        login (ServerLogin): server
        name (str): full folder name
    Raises:
        MailServerError: when the server refuses or fails
    """
    with imap_session(login) as connection:
        status, data = connection.create(_quote(name))
        if status != "OK":
            raise MailServerError(f"CREATE refused: {data!r}")
        connection.subscribe(_quote(name))


def rename_folder(login: ServerLogin, old: str, new: str) -> None:
    """
    Rename a folder (its subfolders follow)

    Args:
        login (ServerLogin): server
        old (str): current name
        new (str): new full name
    Raises:
        MailServerError: when the server refuses or fails
    """
    _folder_command(login, "rename", old, new)


def delete_folder(login: ServerLogin, name: str) -> None:
    """
    Delete a folder and the mail in it

    Args:
        login (ServerLogin): server
        name (str): folder name
    Raises:
        MailServerError: when the server refuses or fails
    """
    _folder_command(login, "delete", name)


def check_login(login: ServerLogin) -> None:
    """
    Verify the IMAP credentials

    Args:
        login (ServerLogin): server
    Raises:
        MailServerError: when the login fails
    """
    with imap_session(login):
        return
