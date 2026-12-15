"""Mail folder tools: list the server folders, move mail into a folder or back to the inbox."""

from typing import Dict, List

from sqlalchemy import select

from controllers.assistant.registry import Tool, ToolArgs, ToolError, ToolParam
from controllers.mail import folders, store
from controllers.mail.transport import INBOX
from db.models import MailFolder

JsonRow = Dict[str, object]


def mail_folders(args: ToolArgs) -> List[JsonRow]:
    """
    List the server folders of every mail account with their stored mail counts

    Args:
        args (ToolArgs): no arguments
    Returns:
        List[JsonRow]: account address, folder name, unread and total mail
    """
    with store.session_scope() as session:
        emails = {account.id: account.email for account in store.list_accounts(session)}
        return [
            {
                "account": emails.get(str(folder["account_id"]), folder["account_id"]),
                "folder": folder["name"],
                "unread": folder["unread"],
                "total": folder["total"],
            }
            for folder in store.list_folders(session, [])
        ]


def _check_target(target: str) -> None:
    """
    Fail unless the target is the inbox or a folder some account has

    Args:
        target (str): folder name
    Raises:
        ToolError: when no account has this folder
    """
    if target == INBOX:
        return
    with store.session_scope() as session:
        known = session.scalars(select(MailFolder.name).where(MailFolder.name == target)).first()
    if known is None:
        raise ToolError(f"No folder '{target}'. Use mail_folders to list them, or INBOX for the inbox.")


def move_mail(args: ToolArgs) -> JsonRow:
    """
    Move mail into a server folder, or back to the inbox with "INBOX"

    Args:
        args (ToolArgs): ids, folder
    Returns:
        JsonRow: target folder, ids moved and ids left in place
    Raises:
        ToolError: when no id or folder is given, or the folder is unknown
    """
    ids = args.strings("ids")
    target = (args.text("folder") or "").strip()
    if not ids or not target:
        raise ToolError("Give ids (from search_mail) and folder (from mail_folders, or INBOX).")
    _check_target(target)
    moved = folders.move_messages(ids, target)
    return {
        "folder": target,
        "moved": moved,
        "not_moved": [mail_id for mail_id in ids if mail_id not in moved],
    }


MAIL_TOOLS = (
    Tool(
        "mail_folders",
        "List the mail folders of every account (server names, with unread and total mail).",
        mail_folders,
        group="people",
    ),
    Tool(
        "move_mail",
        "Move mail into a folder, or out of a folder back to the inbox with folder INBOX. "
        "Mail already there, trashed, or of an account without that folder stays where it is.",
        move_mail,
        (
            ToolParam("ids", "string[]", "mail ids from search_mail", required=True),
            ToolParam("folder", "string", 'target folder from mail_folders, or "INBOX" for the inbox', required=True),
        ),
        writes=True,
        group="people",
    ),
)
