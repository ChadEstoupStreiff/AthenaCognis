"""Folder rules: condition trees picking new mail, actions done on it (first match wins)."""

import json
import logging
import queue
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from controllers.mail import ai_routing, live_events, rule_conditions, rule_log, store
from controllers.mail.folders import rule_accounts
from controllers.mail.imap_client import ServerFolder
from controllers.mail.rule_actions import (
    Action,
    MailSnapshot,
    is_automated,
    reply_cooldown,
    run_actions,
    validate_actions,
)
from controllers.mail.rule_conditions import InvalidRuleError, MailFacts, Node
from controllers.mail.sync_locks import account_lock
from controllers.notifications import hooks as notification_hooks
from db import MailAccount, MailFolder, MailMessage, MailRule

# "Apply to inbox now" looks at this many newest received messages.
APPLY_LIMIT = 1_000
# "Test" looks at this many newest received messages (fewer with AI: one call each).
TEST_LIMIT = 30
AI_TEST_LIMIT = 10
INBOX_MAILBOX = "inbox"

JsonDict = dict[str, object]
# Positions of the AI descriptions a message matches (ai_routing.matching_positions).
AiMatcher = Callable[[MailMessage, Sequence[str]], set[int]]
# Position of the best folder label for a message (ai_routing.pick_folder).
FolderPicker = Callable[[MailMessage, Sequence[str]], int | None]

__all__ = ["InvalidRuleError"]

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RuleInput:
    """Editable fields of a rule."""

    account_ids: list[str]
    name: str
    conditions: Node
    actions: list[Action]
    enabled: bool = True


@dataclass(frozen=True)
class LoadedRule:
    """Rule ready to run."""

    id: str
    name: str
    account_ids: tuple[str, ...]
    tree: Node
    actions: list[Action]


def _default_matcher(message: MailMessage, descriptions: Sequence[str]) -> set[int]:
    """
    Ask the routing model (looked up at call time, so tests can replace it)

    Args:
        message (MailMessage): mail
        descriptions (Sequence[str]): AI descriptions
    Returns:
        set[int]: positions of the matching descriptions
    """
    return ai_routing.matching_positions(message, descriptions)


def _default_picker(message: MailMessage, labels: Sequence[str]) -> int | None:
    """
    Ask the routing model for a folder (looked up at call time)

    Args:
        message (MailMessage): mail
        labels (Sequence[str]): folder labels
    Returns:
        int | None: position of the chosen folder
    """
    return ai_routing.pick_folder(message, labels)


@dataclass(frozen=True)
class AiHelpers:
    """The model calls routing may make (replaced in tests)."""

    matcher: AiMatcher = field(default=_default_matcher)
    picker: FolderPicker = field(default=_default_picker)


@dataclass(frozen=True)
class Plan:
    """What to do with one mail."""

    mail: MailSnapshot
    rule: LoadedRule
    destination: str | None


def _tree_of(rule: MailRule) -> Node:
    """
    Condition tree of a stored rule (legacy single condition converted)

    Args:
        rule (MailRule): rule
    Returns:
        Node: tree
    """
    if rule.conditions:
        tree = json.loads(rule.conditions)
        return tree if isinstance(tree, dict) else {}
    return rule_conditions.legacy_tree(rule.kind, rule.field, rule.pattern)


def _actions_of(rule: MailRule) -> list[Action]:
    """
    Action list of a stored rule (legacy rules move to their folder)

    Args:
        rule (MailRule): rule
    Returns:
        list[Action]: actions
    """
    if rule.actions:
        actions = json.loads(rule.actions)
        return actions if isinstance(actions, list) else []
    return [{"type": "move", "folder": rule.folder}]


def rule_view(rule: MailRule) -> JsonDict:
    """
    Serialize a rule

    Args:
        rule (MailRule): rule
    Returns:
        JsonDict: fields
    """
    return {
        "id": rule.id,
        "account_ids": rule_accounts(rule),
        "name": rule.name,
        "enabled": rule.enabled,
        "position": rule.position,
        "conditions": _tree_of(rule),
        "actions": _actions_of(rule),
    }


def _ordered(session: Session) -> list[MailRule]:
    """
    Load every rule in run order

    Args:
        session (Session): session
    Returns:
        list[MailRule]: rules
    """
    return list(session.scalars(select(MailRule).order_by(MailRule.position)))


def list_rules() -> list[JsonDict]:
    """
    List the rules in run order

    Returns:
        list[JsonDict]: rules
    """
    with store.session_scope() as session:
        return [rule_view(rule) for rule in _ordered(session)]


def _get(session: Session, rule_id: str) -> MailRule:
    """
    Load one rule

    Args:
        session (Session): session
        rule_id (str): id
    Returns:
        MailRule: rule
    Raises:
        NotFoundError: when it does not exist
    """
    rule = session.get(MailRule, rule_id)
    if rule is None:
        raise store.NotFoundError(f"Rule {rule_id} not found.")
    return rule


def _check(session: Session, data: RuleInput) -> None:
    """
    Validate a rule before saving or testing it

    Args:
        session (Session): session
        data (RuleInput): rule fields
    Raises:
        InvalidRuleError: bad condition or action
        NotFoundError: unknown account
    """
    if not data.account_ids:
        raise InvalidRuleError("Pick at least one account.")
    common: set[str] | None = None
    for account_id in data.account_ids:
        store.get_account(session, account_id)
        names = store.folder_names(session, account_id)
        common = names if common is None else common & names
    rule_conditions.validate(data.conditions)
    validate_actions(data.actions, common or set())


def _move_folder(actions: Sequence[Action]) -> str:
    """
    Folder of the move action (kept in the legacy column), empty when none

    Args:
        actions (Sequence[Action]): actions
    Returns:
        str: folder name
    """
    return next(
        (str(action["folder"]) for action in actions if action.get("type") == "move"),
        "",
    )


def save_rule(data: RuleInput, rule_id: str | None = None) -> JsonDict:
    """
    Create a rule (last in order) or overwrite one

    Args:
        data (RuleInput): rule fields
        rule_id (str | None): rule to overwrite, None = new
    Returns:
        JsonDict: saved rule
    Raises:
        InvalidRuleError: bad condition or action
        NotFoundError: unknown account or rule
    """
    with store.session_scope() as session:
        _check(session, data)
        if rule_id is None:
            rule = MailRule(position=len(_ordered(session)), kind="regex", field="any")
            session.add(rule)
        else:
            rule = _get(session, rule_id)
        rule.account_id, rule.name = data.account_ids[0], data.name
        rule.account_ids = json.dumps(list(data.account_ids))
        rule.enabled = data.enabled
        rule.conditions = json.dumps(data.conditions)
        rule.actions = json.dumps(data.actions)
        rule.pattern, rule.folder = "", _move_folder(data.actions)
        session.flush()
        return rule_view(rule)


def delete_rule(rule_id: str) -> None:
    """
    Remove a rule

    Args:
        rule_id (str): id
    Raises:
        NotFoundError: when it does not exist
    """
    with store.session_scope() as session:
        session.delete(_get(session, rule_id))


def reorder_rules(rule_ids: Sequence[str]) -> list[JsonDict]:
    """
    Set the run order (rules left out keep their place after the listed ones)

    Args:
        rule_ids (Sequence[str]): rule ids, first runs first
    Returns:
        list[JsonDict]: rules in the new order
    """
    with store.session_scope() as session:
        rules = _ordered(session)
        rank = {rule_id: index for index, rule_id in enumerate(rule_ids)}
        rules.sort(key=lambda rule: rank.get(rule.id, len(rank) + rule.position))
        for position, rule in enumerate(rules):
            rule.position = position
        return [rule_view(rule) for rule in rules]


def _enabled_rules(session: Session) -> list[LoadedRule]:
    """
    Load the enabled rules, skipping (and logging) broken ones

    Args:
        session (Session): session
    Returns:
        list[LoadedRule]: rules in run order
    """
    loaded: list[LoadedRule] = []
    for rule in _ordered(session):
        if not rule.enabled:
            continue
        tree = _tree_of(rule)
        try:
            rule_conditions.validate(tree)
        except InvalidRuleError as error:
            logger.warning("Rule %s skipped: %s", rule.id, error)
            continue
        loaded.append(
            LoadedRule(
                rule.id, rule.name, tuple(rule_accounts(rule)), tree, _actions_of(rule)
            )
        )
    return loaded


def _sender_kinds(session: Session, message: MailMessage) -> frozenset[str]:
    """
    Kinds of a mail's sender: contact, vip, unknown, first (first mail ever)

    Args:
        session (Session): session
        message (MailMessage): mail
    Returns:
        frozenset[str]: kinds
    """
    sender = store.get_sender(session, message.sender_email)
    kinds: set[str] = set()
    if store.contact_id_of(session, sender) is not None:
        kinds.add("contact")
    if sender.flag == "vip":
        kinds.add("vip")
    if not kinds:
        kinds.add("unknown")
    received = session.scalar(
        select(func.count(MailMessage.id)).where(
            MailMessage.sender_email == message.sender_email,
            MailMessage.mailbox == INBOX_MAILBOX,
        )
    )
    if int(received or 0) <= 1:
        kinds.add("first")
    return frozenset(kinds)


def _headers_of(message: MailMessage) -> dict[str, str]:
    """
    Stored headers of a mail

    Args:
        message (MailMessage): mail
    Returns:
        dict[str, str]: lowercase name → value, empty for mail stored before headers
    """
    headers = json.loads(message.headers) if message.headers else {}
    return headers if isinstance(headers, dict) else {}


def facts_of(
    session: Session, message: MailMessage, ai: Callable[[str], bool]
) -> MailFacts:
    """
    What the conditions read about a mail

    Args:
        session (Session): session
        message (MailMessage): mail
        ai (Callable[[str], bool]): AI description judge
    Returns:
        MailFacts: facts
    """
    return MailFacts(
        sender=f"{message.sender_name} <{message.sender_email}>",
        recipients=f"{message.recipients}, {message.cc}",
        subject=message.subject,
        body=message.body_text,
        attachments=json.loads(message.attachments or "[]"),
        attachment_bytes=message.attachment_bytes,
        headers=_headers_of(message),
        received=message.date,
        sender_kinds=_sender_kinds(session, message),
        sender_email=message.sender_email,
        ai=ai,
    )


def ai_judge(
    message: MailMessage, descriptions: Sequence[str], matcher: AiMatcher
) -> Callable[[str], bool]:
    """
    Judge of AI descriptions asking the model once, on first use

    Args:
        message (MailMessage): mail
        descriptions (Sequence[str]): every AI description the rules may ask about
        matcher (AiMatcher): model call
    Returns:
        Callable[[str], bool]: description → matches
    """
    hits: set[str] | None = None

    def judge(description: str) -> bool:
        """
        Whether the model finds the description fits the mail

        Args:
            description (str): AI description
        Returns:
            bool: True when it fits
        """
        nonlocal hits
        if hits is None:
            positions = matcher(message, descriptions)
            hits = {descriptions[position] for position in positions}
        return description in hits

    return judge


def folder_labels(session: Session, account_id: str) -> dict[str, str]:
    """
    Readable labels of an account's folders

    Args:
        session (Session): session
        account_id (str): account id
    Returns:
        dict[str, str]: folder name → "Parent / Child"
    """
    rows = session.scalars(
        select(MailFolder)
        .where(MailFolder.account_id == account_id)
        .order_by(MailFolder.position)
    )
    return {
        row.name: " / ".join(ServerFolder(row.name, row.delimiter).path())
        for row in rows
    }


def destination_of(
    actions: Sequence[Action],
    message: MailMessage,
    labels: dict[str, str],
    picker: FolderPicker,
) -> str | None:
    """
    Folder a rule sends a mail to: its move folder, or the AI pick

    Args:
        actions (Sequence[Action]): rule actions
        message (MailMessage): mail
        labels (dict[str, str]): account folders → labels
        picker (FolderPicker): AI folder pick
    Returns:
        str | None: folder name, None when the mail stays
    """
    for action in actions:
        if action.get("type") == "move":
            return str(action["folder"])
        if action.get("type") == "ai_folder":
            chosen = action.get("folders")
            names = [str(name) for name in chosen] if isinstance(chosen, list) else []
            names = names or list(labels)
            position = picker(message, [labels.get(name, name) for name in names])
            return None if position is None else names[position]
    return None


def snapshot_of(message: MailMessage) -> MailSnapshot:
    """
    Copy the mail fields the actions need

    Args:
        message (MailMessage): mail
    Returns:
        MailSnapshot: snapshot
    """
    return MailSnapshot(
        message_id=message.id,
        account_id=message.account_id,
        sender_email=message.sender_email,
        sender_name=message.sender_name,
        recipients=message.recipients,
        subject=message.subject,
        body_text=message.body_text,
        date=message.date,
        headers=_headers_of(message),
    )


def _may_reply(session: Session, rule: LoadedRule, mail: MailSnapshot) -> bool:
    """
    Whether an auto-reply may go to this sender (no robots, no own address, cooldown)

    Args:
        session (Session): session
        rule (LoadedRule): rule
        mail (MailSnapshot): mail
    Returns:
        bool: True when a reply is allowed
    """
    own = {email.lower() for email in session.scalars(select(MailAccount.email))}
    if is_automated(mail.headers) or mail.sender_email.lower() in own:
        return False
    return not rule_log.recently_replied(
        session,
        rule.id,
        mail.sender_email,
        store.utc_now(),
        reply_cooldown(rule.actions),
    )


def _plan(
    session: Session, message: MailMessage, rules: Sequence[LoadedRule], ai: AiHelpers
) -> Plan | None:
    """
    Find the first rule of the mail's account that matches it

    Args:
        session (Session): session
        message (MailMessage): mail
        rules (Sequence[LoadedRule]): enabled rules, in order
        ai (AiHelpers): model calls
    Returns:
        Plan | None: what to do, None when no rule matches
    """
    own = [rule for rule in rules if message.account_id in rule.account_ids]
    descriptions = [
        text for rule in own for text in rule_conditions.ai_descriptions(rule.tree)
    ]
    facts = facts_of(session, message, ai_judge(message, descriptions, ai.matcher))
    for rule in own:
        if rule_conditions.matches(rule.tree, facts):
            labels = folder_labels(session, message.account_id)
            destination = destination_of(rule.actions, message, labels, ai.picker)
            return Plan(snapshot_of(message), rule, destination)
    return None


def route(message_ids: Sequence[str], ai: AiHelpers | None = None) -> set[str]:
    """
    Run the first matching rule on each received message

    Args:
        message_ids (Sequence[str]): candidate messages (non-inbox ones ignored)
        ai (AiHelpers | None): model calls, None = the routing model
    Returns:
        set[str]: ids of the messages a rule acted on
    """
    helpers = ai or AiHelpers()
    with store.session_scope() as session:
        rules = _enabled_rules(session)
        if not rules or not message_ids:
            return set()
        messages = session.scalars(
            select(MailMessage).where(
                MailMessage.id.in_(message_ids),
                MailMessage.mailbox == INBOX_MAILBOX,
                store.not_trashed(),
            )
        ).all()
        plans = [plan for m in messages if (plan := _plan(session, m, rules, helpers))]
    acted: set[str] = set()
    for plan in plans:
        rule = plan.rule
        # Checked per mail, after the previous ones logged their replies.
        with store.session_scope() as session:
            may_reply = _may_reply(session, rule, plan.mail)
        done = run_actions(plan.mail, rule.actions, plan.destination, may_reply)
        rule_log.record(plan.mail.account_id, (rule.id, rule.name), plan.mail, done)
        if done:
            acted.add(plan.mail.message_id)
            notification_hooks.rule_matched(
                rule.name,
                plan.mail.account_id,
                plan.mail.sender_email,
                plan.mail.subject,
                [action.type for action in done],
                message_id=plan.mail.message_id,
            )
    return acted


def route_by_account(message_ids: Sequence[str]) -> set[str]:
    """
    Route messages account by account, each under its sync lock (no overlap with a sync)

    Args:
        message_ids (Sequence[str]): candidate messages
    Returns:
        set[str]: ids of the messages a rule acted on
    """
    with store.session_scope() as session:
        accounts: dict[str, list[str]] = {}
        for message_id, account_id in session.execute(
            select(MailMessage.id, MailMessage.account_id).where(
                MailMessage.id.in_(message_ids)
            )
        ):
            accounts.setdefault(account_id, []).append(message_id)
    acted: set[str] = set()
    for account_id, ids in accounts.items():
        with account_lock(account_id):
            acted_here = route(ids)
        if acted_here:
            live_events.publish(
                live_events.MailEvent("routed", account_id, len(acted_here))
            )
        acted.update(acted_here)
    return acted


class RuleRouter:
    """Daemon thread routing new mail (AI rules are slow: never inside a sync)."""

    jobs: "queue.Queue[list[str]]" = queue.Queue()
    thread: threading.Thread | None = None
    guard = threading.Lock()

    @classmethod
    def enqueue(cls, message_ids: Sequence[str]) -> None:
        """
        Queue messages for routing, starting the thread once

        Args:
            message_ids (Sequence[str]): candidate messages
        """
        if not message_ids:
            return
        cls.jobs.put(list(message_ids))
        with cls.guard:
            if cls.thread is None:
                cls.thread = threading.Thread(
                    target=cls.run, name="mail-rules", daemon=True
                )
                cls.thread.start()

    @classmethod
    def run(cls) -> None:
        """
        Route queued messages one batch at a time

        Returns:
            None
        """
        while True:
            ids = cls.jobs.get()
            try:
                acted = route_by_account(ids)
            except Exception:
                logger.exception("Folder routing crashed on a batch")
                continue
            if acted:
                logger.info("Folder rules acted on %d mails", len(acted))


def queue_routing(message_ids: Sequence[str]) -> None:
    """
    Route new received mail in the background

    Args:
        message_ids (Sequence[str]): newly stored messages
    """
    RuleRouter.enqueue(message_ids)


def _inbox_ids(session: Session, account_ids: Sequence[str], limit: int) -> list[str]:
    """
    Newest received mail ids

    Args:
        session (Session): session
        account_ids (Sequence[str]): only these accounts, empty for all
        limit (int): maximum ids
    Returns:
        list[str]: ids, newest first
    """
    statement = (
        select(MailMessage.id)
        .where(MailMessage.mailbox == INBOX_MAILBOX, store.not_trashed())
        .order_by(MailMessage.date.desc())
        .limit(limit)
    )
    if account_ids:
        statement = statement.where(MailMessage.account_id.in_(account_ids))
    return list(session.scalars(statement))


def apply_to_inbox(account_ids: Sequence[str]) -> int:
    """
    Queue the newest received mail already stored for routing (runs in the background)

    Args:
        account_ids (Sequence[str]): only these accounts, empty for all
    Returns:
        int: messages queued
    """
    with store.session_scope() as session:
        ids = _inbox_ids(session, account_ids, APPLY_LIMIT)
    queue_routing(ids)
    return len(ids)


def _uses_ai(data: RuleInput) -> bool:
    """
    Whether testing a rule calls the model

    Args:
        data (RuleInput): rule
    Returns:
        bool: True with AI conditions or an AI folder pick
    """
    has_pick = any(action.get("type") == "ai_folder" for action in data.actions)
    return has_pick or bool(rule_conditions.ai_descriptions(data.conditions))


def _caught_view(
    message: MailMessage, folder: str | None, labels: dict[str, str]
) -> JsonDict:
    """
    Serialize a mail a tested rule catches

    Args:
        message (MailMessage): mail
        folder (str | None): target folder, None when it stays
        labels (dict[str, str]): folder labels
    Returns:
        JsonDict: mail and target
    """
    return {
        "id": message.id,
        "sender_email": message.sender_email,
        "sender_name": message.sender_name,
        "subject": message.subject,
        "date": message.date.isoformat(),
        "folder": folder,
        "folder_label": labels.get(folder, folder) if folder else None,
    }


def test_rule(data: RuleInput, ai: AiHelpers | None = None) -> list[JsonDict]:
    """
    List the recent received mail a rule would catch, doing nothing

    Args:
        data (RuleInput): rule (saved or not)
        ai (AiHelpers | None): model calls, None = the routing model
    Returns:
        list[JsonDict]: caught mail and its target folder
    Raises:
        InvalidRuleError: bad condition or action
        NotFoundError: unknown account
    """
    helpers = ai or AiHelpers()
    limit = AI_TEST_LIMIT if _uses_ai(data) else TEST_LIMIT
    descriptions = rule_conditions.ai_descriptions(data.conditions)
    caught: list[JsonDict] = []
    with store.session_scope() as session:
        _check(session, data)
        labels_by_account: dict[str, dict[str, str]] = {}
        for message_id in _inbox_ids(session, data.account_ids, limit):
            message = store.get_message(session, message_id)
            labels = labels_by_account.setdefault(
                message.account_id, folder_labels(session, message.account_id)
            )
            judge = ai_judge(message, descriptions, helpers.matcher)
            facts = facts_of(session, message, judge)
            if rule_conditions.matches(data.conditions, facts):
                folder = destination_of(data.actions, message, labels, helpers.picker)
                caught.append(_caught_view(message, folder, labels))
    return caught
