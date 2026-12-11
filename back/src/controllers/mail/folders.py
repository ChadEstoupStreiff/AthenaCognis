"""Server folders: move mail between them (inbox included), rename and delete them."""

import json
import logging
from collections.abc import Sequence
from dataclasses import dataclass, field

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from controllers.mail import store
from controllers.mail.imap_client import MailServerError
from controllers.mail.transport import (
    FOLDER_MAILBOX,
    INBOX,
    AccountLink,
    MessageRef,
    MovedMail,
    transport_for,
)
from db import MailFolder, MailMessage, MailRule

INBOX_MAILBOX = "inbox"
MAX_FOLDER_NAME_CHARS = 255
# Level separator when the account has no folder to copy it from.
DEFAULT_DELIMITER = "/"

logger = logging.getLogger(__name__)


class FolderError(ValueError):
    """The folder name cannot be used."""


@dataclass
class AccountMoves:
    """Messages of one account to move, with how to reach its server."""

    link: AccountLink
    refs: list[MessageRef] = field(default_factory=list)


def mailbox_of(target: str) -> str:
    """
    Stored mailbox of mail living in a server folder

    Args:
        target (str): folder name ("INBOX" for the inbox)
    Returns:
        str: inbox or folder
    """
    return INBOX_MAILBOX if target == INBOX else FOLDER_MAILBOX


def _is_in(message: MailMessage, target: str) -> bool:
    """
    Whether a message already lives in the target folder

    Args:
        message (MailMessage): message
        target (str): folder name
    Returns:
        bool: True when nothing has to move
    """
    return message.folder == target and message.mailbox == mailbox_of(target)


def _plan(session: Session, ids: Sequence[str], target: str) -> dict[str, AccountMoves]:
    """
    Group the movable messages per account (target unknown to an account: skipped)

    Args:
        session (Session): session
        ids (Sequence[str]): message ids
        target (str): folder name
    Returns:
        dict[str, AccountMoves]: account id → server and messages
    """
    messages = session.scalars(
        select(MailMessage).where(MailMessage.id.in_(ids), store.not_trashed())
    ).all()
    plans: dict[str, AccountMoves] = {}
    for message in messages:
        account_id = message.account_id
        if _is_in(message, target):
            continue
        if account_id not in plans:
            if target != INBOX and target not in store.folder_names(
                session, account_id
            ):
                continue
            account = store.get_account(session, account_id)
            plans[account_id] = AccountMoves(store.link_of(account))
        ref = MessageRef(message.folder, message.uid, message.remote_id)
        plans[account_id].refs.append(ref)
    return plans


def _stored(
    session: Session, account_id: str, folder: str, uid: int
) -> MailMessage | None:
    """
    Load the stored message of a server folder UID

    Args:
        session (Session): session
        account_id (str): account id
        folder (str): server folder name
        uid (int): UID in that folder
    Returns:
        MailMessage | None: row, None when not stored
    """
    return session.scalars(
        select(MailMessage).where(
            MailMessage.account_id == account_id,
            MailMessage.folder == folder,
            MailMessage.uid == uid,
        )
    ).first()


def apply_moves(
    session: Session, account_id: str, moved: Sequence[MovedMail], target: str
) -> None:
    """
    Follow server moves locally: new folder and UID, or drop the row to refetch it

    Args:
        session (Session): session
        account_id (str): account id
        moved (Sequence[MovedMail]): messages the server moved
        target (str): folder name
    """
    mailbox = mailbox_of(target)
    for item in moved:
        row = _stored(session, account_id, item.ref.folder, item.ref.uid)
        if row is None:
            continue
        new_uid = item.uid
        if new_uid is None and item.remote_id is not None:
            new_uid = store.last_uid(session, account_id, mailbox, target) + 1
        if new_uid is None or _stored(session, account_id, target, new_uid) is not None:
            # New UID unknown (the next sync fetches it), or a sync stored it already.
            session.delete(row)
            session.flush()
            continue
        row.folder, row.uid, row.mailbox = target, new_uid, mailbox
        if item.remote_id is not None:
            row.remote_id = item.remote_id
        session.flush()


def move_messages(ids: Sequence[str], target: str) -> list[str]:
    """
    Move messages into a server folder ("INBOX" for the inbox), per account

    Args:
        ids (Sequence[str]): message ids (trashed, unknown or already there: skipped)
        target (str): folder name
    Returns:
        list[str]: ids of the messages moved (refused ones are logged)
    """
    with store.session_scope() as session:
        plans = _plan(session, ids, target)
        by_ref = {
            (row.account_id, row.folder, row.uid): row.id
            for row in session.scalars(
                select(MailMessage).where(MailMessage.id.in_(ids))
            )
        }
    moved_ids: list[str] = []
    for account_id, plan in plans.items():
        try:
            moved = transport_for(plan.link).move(plan.refs, target)
        except MailServerError as error:
            logger.warning("Mail of %s not moved: %s", account_id, error)
            continue
        moved_ids.extend(
            by_ref[(account_id, item.ref.folder, item.ref.uid)] for item in moved
        )
        with store.session_scope() as session:
            apply_moves(session, account_id, moved, target)
    return moved_ids


def _folder(session: Session, account_id: str, name: str) -> MailFolder:
    """
    Load a stored server folder

    Args:
        session (Session): session
        account_id (str): account id
        name (str): folder name
    Returns:
        MailFolder: folder
    Raises:
        NotFoundError: when the account has no such folder
    """
    folder = session.scalars(
        select(MailFolder).where(
            MailFolder.account_id == account_id, MailFolder.name == name
        )
    ).first()
    if folder is None:
        raise store.NotFoundError(f"Folder {name} not found.")
    return folder


def renamed(folder: MailFolder, leaf: str) -> str:
    """
    Full name of a folder after renaming its last level (parent kept)

    Args:
        folder (MailFolder): folder
        leaf (str): new last level
    Returns:
        str: new full name
    Raises:
        FolderError: when the name is empty, holds the separator or is too long
    """
    leaf = leaf.strip()
    separator = folder.delimiter
    if not leaf or (separator and separator in leaf):
        raise FolderError("Folder name must be non-empty, without the level separator.")
    parent, found, _ = folder.name.rpartition(separator) if separator else ("", "", "")
    name = f"{parent}{separator}{leaf}" if found else leaf
    if len(name) > MAX_FOLDER_NAME_CHARS:
        raise FolderError(f"Folder name is longer than {MAX_FOLDER_NAME_CHARS} chars.")
    return name


def _delimiter_for(session: Session, account_id: str, parent: str | None) -> str:
    """
    Level separator of a new folder: its parent's, else the account's, else "/"

    Args:
        session (Session): session
        account_id (str): account id
        parent (str | None): parent folder, None = top level
    Returns:
        str: separator
    """
    if parent is not None:
        known = _folder(session, account_id, parent).delimiter
        if known:
            return known
    any_folder = session.scalars(
        select(MailFolder.delimiter).where(
            MailFolder.account_id == account_id, MailFolder.delimiter.isnot(None)
        )
    ).first()
    return any_folder or DEFAULT_DELIMITER


def create_folder(account_id: str, parent: str | None, leaf: str) -> str:
    """
    Create a folder (top level or below a parent) on the server, then locally

    Args:
        account_id (str): account id
        parent (str | None): parent folder name, None = top level
        leaf (str): new folder's own name
    Returns:
        str: full name
    Raises:
        NotFoundError: unknown account or parent
        FolderError: unusable or already used name
        MailServerError: when the server refuses
    """
    with store.session_scope() as session:
        separator = _delimiter_for(session, account_id, parent)
        leaf = leaf.strip()
        if not leaf or separator in leaf:
            raise FolderError(
                "Folder name must be non-empty, without the level separator."
            )
        name = f"{parent}{separator}{leaf}" if parent else leaf
        if len(name) > MAX_FOLDER_NAME_CHARS:
            raise FolderError(
                f"Folder name is longer than {MAX_FOLDER_NAME_CHARS} chars."
            )
        if name in store.folder_names(session, account_id) or name.upper() == INBOX:
            raise FolderError(f"A folder named {name} already exists.")
        position = len(store.folder_names(session, account_id))
        link = store.link_of(store.get_account(session, account_id))
    transport_for(link).create_folder(name)
    with store.session_scope() as session:
        session.add(
            MailFolder(
                account_id=account_id, name=name, position=position, delimiter=separator
            )
        )
    return name


def _family(session: Session, account_id: str, folder: MailFolder) -> list[MailFolder]:
    """
    A folder and its subfolders

    Args:
        session (Session): session
        account_id (str): account id
        folder (MailFolder): folder
    Returns:
        list[MailFolder]: the folder first, then its subfolders
    """
    prefix = f"{folder.name}{folder.delimiter}" if folder.delimiter else None
    children = [
        other
        for other in session.scalars(
            select(MailFolder).where(MailFolder.account_id == account_id)
        )
        if prefix is not None and other.name.startswith(prefix)
    ]
    return [folder, *children]


def _retargeted(
    action: dict[str, object], mapping: dict[str, str | None]
) -> dict[str, object] | None:
    """
    An action with renamed folders; None when its only folder was deleted

    Args:
        action (dict[str, object]): rule action
        mapping (dict[str, str | None]): old folder → new name, None = deleted
    Returns:
        dict[str, object] | None: updated action, None to drop it
    """
    if action.get("type") == "move":
        folder = str(action.get("folder"))
        if folder not in mapping:
            return action
        target = mapping[folder]
        return None if target is None else {**action, "folder": target}
    chosen = action.get("folders")
    if action.get("type") != "ai_folder" or not isinstance(chosen, list):
        return action
    kept = [
        mapping.get(str(name), str(name))
        for name in chosen
        if mapping.get(str(name), "") is not None
    ]
    return None if chosen and not kept else {**action, "folders": kept}


def rule_accounts(rule: MailRule) -> list[str]:
    """
    Accounts a rule runs on

    Args:
        rule (MailRule): rule
    Returns:
        list[str]: account ids (the legacy single account when no list is stored)
    """
    stored = json.loads(rule.account_ids) if rule.account_ids else None
    if isinstance(stored, list) and stored:
        return [str(account_id) for account_id in stored]
    return [rule.account_id]


def _touches(rule: MailRule, mapping: dict[str, str | None]) -> bool:
    """
    Whether a rule's actions name a renamed or deleted folder

    Args:
        rule (MailRule): rule
        mapping (dict[str, str | None]): old folder → new name, None = deleted
    Returns:
        bool: True when an action targets one of the folders
    """
    text = rule.actions or json.dumps([{"type": "move", "folder": rule.folder}])
    return any(json.dumps(name) in text for name in mapping)


def _drop_account(rule: MailRule, account_id: str) -> None:
    """
    Stop a multi-account rule running on one account (its folders changed there)

    Args:
        rule (MailRule): rule spanning several accounts
        account_id (str): account to drop
    """
    remaining = [other for other in rule_accounts(rule) if other != account_id]
    rule.account_ids = json.dumps(remaining)
    rule.account_id = remaining[0]


def _retarget_rules(
    session: Session, account_id: str, mapping: dict[str, str | None]
) -> None:
    """
    Follow a folder rename/delete in rules of an account

    Single-account rules point at the new names (actions on deleted folders dropped);
    multi-account rules naming these folders stop running on this account instead.

    Args:
        session (Session): session
        account_id (str): account id
        mapping (dict[str, str | None]): old folder → new name, None = deleted
    """
    for rule in session.scalars(select(MailRule)):
        accounts = rule_accounts(rule)
        if account_id not in accounts:
            continue
        if len(accounts) > 1:
            if _touches(rule, mapping):
                _drop_account(rule, account_id)
            continue
        stored = json.loads(rule.actions) if rule.actions else None
        legacy: list[dict[str, object]] = [{"type": "move", "folder": rule.folder}]
        actions: list[dict[str, object]] = (
            stored if isinstance(stored, list) else legacy
        )
        kept = [
            new
            for action in actions
            if (new := _retargeted(action, mapping)) is not None
        ]
        if not kept:
            session.delete(rule)
            continue
        rule.actions = json.dumps(kept)
        rule.folder = next(
            (str(action["folder"]) for action in kept if action.get("type") == "move"),
            "",
        )


def _rename_local(session: Session, account_id: str, old: str, new: str) -> None:
    """
    Follow a server rename: the folder, its subfolders, their mail and rules

    Args:
        session (Session): session
        account_id (str): account id
        old (str): old full name
        new (str): new full name
    """
    family = _family(session, account_id, _folder(session, account_id, old))
    _retarget_rules(
        session,
        account_id,
        {member.name: f"{new}{member.name[len(old) :]}" for member in family},
    )
    for member in family:
        before = member.name
        after = f"{new}{before[len(old) :]}"
        member.name = after
        session.execute(
            update(MailMessage)
            .where(
                MailMessage.account_id == account_id,
                MailMessage.mailbox == FOLDER_MAILBOX,
                MailMessage.folder == before,
            )
            .values(folder=after)
        )


def rename_folder(account_id: str, name: str, leaf: str) -> str:
    """
    Rename the last level of a folder, on the server then locally

    Args:
        account_id (str): account id
        name (str): current full name
        leaf (str): new last level
    Returns:
        str: new full name
    Raises:
        NotFoundError: unknown account or folder
        FolderError: unusable or already used name
        MailServerError: when the server refuses
    """
    with store.session_scope() as session:
        folder = _folder(session, account_id, name)
        new_name = renamed(folder, leaf)
        if new_name in store.folder_names(session, account_id):
            raise FolderError(f"A folder named {new_name} already exists.")
        link = store.link_of(store.get_account(session, account_id))
    transport_for(link).rename_folder(name, new_name)
    with store.session_scope() as session:
        _rename_local(session, account_id, name, new_name)
    return new_name


def delete_folder(account_id: str, name: str) -> int:
    """
    Delete a folder (subfolders included) on the server, then its stored mail and rules

    Args:
        account_id (str): account id
        name (str): folder name
    Returns:
        int: folders removed locally
    Raises:
        NotFoundError: unknown account or folder
        MailServerError: when the server refuses
    """
    with store.session_scope() as session:
        _folder(session, account_id, name)
        link = store.link_of(store.get_account(session, account_id))
    transport_for(link).delete_folder(name)
    with store.session_scope() as session:
        family = _family(session, account_id, _folder(session, account_id, name))
        names = [member.name for member in family]
        session.execute(
            delete(MailMessage).where(
                MailMessage.account_id == account_id,
                MailMessage.mailbox == FOLDER_MAILBOX,
                MailMessage.folder.in_(names),
            )
        )
        _retarget_rules(session, account_id, dict.fromkeys(names))
        for member in family:
            session.delete(member)
    return len(names)
