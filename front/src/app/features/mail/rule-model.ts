import type {
  MailSender,
  MailCondition,
  MailConditionGroup,
  MailConditionNode,
  MailConditionType,
  MailRuleAction,
  MailRuleActionType,
  MailRuleInput,
} from '@domain/contracts';

/** Groups nest at most this deep (the server refuses more). */
export const MAX_GROUP_DEPTH = 3;
/** Every condition type with its label, in menu order. */
export const CONDITION_TYPES: readonly {
  readonly type: MailConditionType;
  readonly label: string;
}[] = [
  { type: 'regex', label: 'Text matches regex' },
  { type: 'ai', label: 'AI: mail is about…' },
  { type: 'sender', label: 'Sender is' },
  { type: 'attachment', label: 'Has attachment' },
  { type: 'time', label: 'Received between' },
  { type: 'header', label: 'Header matches' },
];
/** Every action type with its label, in menu order. */
export const ACTION_TYPES: readonly {
  readonly type: MailRuleActionType;
  readonly label: string;
}[] = [
  { type: 'move', label: 'Move to folder' },
  { type: 'ai_folder', label: 'AI picks the folder' },
  { type: 'reply', label: 'Auto-reply' },
  { type: 'forward', label: 'Forward to' },
  { type: 'trash_after', label: 'Move to Trash after' },
];
const DEFAULT_TRASH_DAYS = 7;
/** Days before an auto-reply answers the same sender again. */
export const DEFAULT_COOLDOWN_DAYS = 4;

/** Position of a node in the tree: item indexes from the root group. */
export type NodePath = readonly number[];

/**
 * Whether a node is a group.
 *
 * @param node - Condition or group.
 * @returns True for groups.
 */
export function isGroup(node: MailConditionNode): node is MailConditionGroup {
  return 'items' in node;
}

/**
 * Browser time zone (time conditions), UTC when unknown.
 *
 * @returns IANA zone name.
 */
export function localZone(): string {
  return Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
}

/**
 * Fresh condition of a type, with usable defaults.
 *
 * @param type - Condition type.
 * @returns Condition.
 */
export function newCondition(type: MailConditionType): MailCondition {
  switch (type) {
    case 'regex':
      return { type, field: 'from', pattern: '' };
    case 'ai':
      return { type, description: '' };
    case 'sender':
      return { type, value: 'unknown' };
    case 'attachment':
      return { type, kind: 'any', min_kb: null };
    case 'time':
      return { type, days: [], start: '18:00', end: '08:00', tz: localZone() };
    case 'header':
      return { type, name: 'List-Id', pattern: '' };
  }
}

/**
 * Fresh action of a type.
 *
 * @param type - Action type.
 * @param folder - Default folder of a move.
 * @returns Action.
 */
export function newAction(type: MailRuleActionType, folder = ''): MailRuleAction {
  switch (type) {
    case 'move':
      return { type, folder };
    case 'ai_folder':
      return { type, folders: [] };
    case 'reply':
      return { type, subject: '', body: '', cooldown_days: DEFAULT_COOLDOWN_DAYS };
    case 'forward':
      return { type, to: '' };
    case 'trash_after':
      return { type, days: DEFAULT_TRASH_DAYS };
  }
}

/**
 * Copy of a group with one item replaced (or removed with `null`).
 *
 * @param group - Group.
 * @param index - Item position.
 * @param node - New item, null to remove it.
 * @returns New group.
 */
export function withItem(
  group: MailConditionGroup,
  index: number,
  node: MailConditionNode | null,
): MailConditionGroup {
  const items =
    node === null
      ? group.items.filter((_, position) => position !== index)
      : group.items.map((item, position) => (position === index ? node : item));
  return { ...group, items };
}

/**
 * Whether an action list moves mail somewhere (move or AI pick): one at most.
 *
 * @param actions - Actions.
 * @returns True when a destination is set.
 */
export function hasDestination(actions: readonly MailRuleAction[]): boolean {
  return actions.some((action) => action.type === 'move' || action.type === 'ai_folder');
}

/**
 * Action types still addable (only one destination per rule).
 *
 * @param actions - Current actions.
 * @returns Addable types with labels.
 */
export function addableActions(
  actions: readonly MailRuleAction[],
): { readonly type: MailRuleActionType; readonly label: string }[] {
  const destination = hasDestination(actions);
  return ACTION_TYPES.filter(
    (entry) => !destination || (entry.type !== 'move' && entry.type !== 'ai_folder'),
  );
}

/**
 * Condition tree of a new rule: one empty sender regex.
 *
 * @returns Group.
 */
export function newTree(): MailConditionGroup {
  return { op: 'all', items: [newCondition('regex')] };
}

/** Address offered by a "sender is one of" picker. */
export interface SenderOption {
  readonly email: string;
  readonly label: string;
}

/**
 * Addresses a "sender is one of" picker offers: known senders, plus picked ones not among them.
 *
 * @param senders - Known senders, latest first.
 * @param picked - Addresses already in the condition.
 * @returns Options, picked unknown addresses first.
 */
export function senderOptions(
  senders: readonly Pick<MailSender, 'email' | 'name'>[],
  picked: readonly string[],
): SenderOption[] {
  const known = senders.map((sender) => ({
    email: sender.email,
    label: sender.name ? `${sender.name} <${sender.email}>` : sender.email,
  }));
  const knownEmails = new Set(known.map((option) => option.email.toLowerCase()));
  const extra = picked
    .filter((email) => !knownEmails.has(email.toLowerCase()))
    .map((email) => ({ email, label: email }));
  return [...extra, ...known];
}

/**
 * Actions kept usable after the rule's accounts changed: folders all accounts lack are
 * replaced (move) or dropped (AI pick list).
 *
 * @param actions - Actions.
 * @param folders - Folder names every account of the rule has.
 * @returns Actions.
 */
export function fitActions(
  actions: readonly MailRuleAction[],
  folders: readonly string[],
): MailRuleAction[] {
  const known = new Set(folders);
  return actions.map((action) => {
    if (action.type === 'move' && !known.has(action.folder)) {
      return { ...action, folder: folders[0] ?? '' };
    }
    if (action.type === 'ai_folder') {
      return { ...action, folders: action.folders.filter((name) => known.has(name)) };
    }
    return action;
  });
}

/** What a rule description needs besides the rule. */
export interface DescribeContext {
  /** Emails of the rule's accounts, empty to leave them out. */
  readonly accountEmails: readonly string[];
  /** Readable label of a folder name. */
  readonly folderLabel: (name: string) => string;
}

const FIELD_TEXT: Readonly<Record<string, string>> = {
  from: 'the sender',
  to: 'the recipients',
  subject: 'the subject',
  body: 'the body',
  any: 'the sender, recipients, subject or body',
};
const SENDER_TEXT: Readonly<Record<string, string>> = {
  contact: 'the sender is in People',
  vip: 'the sender is a VIP',
  unknown: 'the sender is unknown (not in People, not VIP)',
  first: 'the sender writes for the first time',
};
const ATTACHMENT_TEXT: Readonly<Record<string, string>> = {
  any: 'an attachment',
  pdf: 'a PDF attachment',
  image: 'an image attachment',
  document: 'a document attachment',
  archive: 'an archive attachment',
};
const DAY_NAMES = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
/** Listed addresses spelled out up to this count, then summarized. */
const MAX_LISTED = 3;

/**
 * Join phrases as English prose: "a", "a and b", "a, b and c".
 *
 * @param parts - Phrases.
 * @param word - Last joining word.
 * @returns Sentence part.
 */
export function joinWords(parts: readonly string[], word = 'and'): string {
  if (parts.length <= 1) {
    return parts[0] ?? '';
  }
  return `${parts.slice(0, -1).join(', ')} ${word} ${parts.at(-1) ?? ''}`;
}

/**
 * English phrase of a sender condition.
 *
 * @param condition - Sender condition.
 * @returns Phrase.
 */
function senderText(condition: Extract<MailCondition, { type: 'sender' }>): string {
  if (condition.value !== 'listed') {
    return SENDER_TEXT[condition.value] ?? 'the sender matches';
  }
  const emails = condition.emails ?? [];
  return emails.length > MAX_LISTED
    ? `the sender is one of ${String(emails.length)} chosen addresses`
    : `the sender is ${joinWords(emails, 'or')}`;
}

/**
 * English phrase of a time window condition.
 *
 * @param condition - Time condition.
 * @returns Phrase.
 */
function timeText(condition: Extract<MailCondition, { type: 'time' }>): string {
  const days =
    condition.days.length === 0
      ? 'any day'
      : `on ${joinWords(condition.days.map((day) => DAY_NAMES[day] ?? '?'))}`;
  return `it arrives between ${condition.start} and ${condition.end} ${days} (${condition.tz})`;
}

/**
 * English phrase of one condition, negation aside.
 *
 * @param condition - Condition.
 * @returns Phrase.
 */
function conditionText(condition: MailCondition): string {
  switch (condition.type) {
    case 'regex':
      return `${FIELD_TEXT[condition.field] ?? 'the text'} matches /${condition.pattern}/`;
    case 'ai':
      return `the AI finds it is about "${condition.description}"`;
    case 'sender':
      return senderText(condition);
    case 'attachment': {
      const size = condition.min_kb ? ` of at least ${String(condition.min_kb)} KB in total` : '';
      return `it has ${ATTACHMENT_TEXT[condition.kind] ?? 'an attachment'}${size}`;
    }
    case 'time':
      return timeText(condition);
    case 'header':
      return `its "${condition.name}" header matches /${condition.pattern}/`;
  }
}

/**
 * English phrase of a condition tree (groups in parentheses, negations spelled out).
 *
 * @param node - Condition or group.
 * @param nested - Whether the node sits inside another group.
 * @returns Phrase, empty for an empty group.
 */
export function describeConditions(node: MailConditionNode, nested = false): string {
  if (!isGroup(node)) {
    const text = conditionText(node);
    return node.not ? `not (${text})` : text;
  }
  if (node.items.length === 0) {
    return node.not ? 'nothing' : '';
  }
  const parts = node.items.map((item) => describeConditions(item, true)).filter(Boolean);
  const joined = parts.join(node.op === 'all' ? ' and ' : ' or ');
  const grouped = nested && parts.length > 1 ? `(${joined})` : joined;
  return node.not ? `not (${joined})` : grouped;
}

/**
 * English phrase of an auto-reply action.
 *
 * @param action - Reply action.
 * @returns Phrase.
 */
function replyText(action: Extract<MailRuleAction, { type: 'reply' }>): string {
  const subject = action.subject.trim() ? ` "${action.subject.trim()}"` : '';
  const days = action.cooldown_days ?? DEFAULT_COOLDOWN_DAYS;
  const pace = days === 0 ? 'to every mail' : `once per sender every ${String(days)} days`;
  return `send the auto-reply${subject} (${pace}, never to lists or robots)`;
}

/**
 * English phrase of one action.
 *
 * @param action - Action.
 * @param folderLabel - Readable label of a folder name.
 * @returns Phrase.
 */
function actionText(action: MailRuleAction, folderLabel: (name: string) => string): string {
  switch (action.type) {
    case 'move':
      return `move it to ${folderLabel(action.folder)}`;
    case 'ai_folder':
      return action.folders.length === 0
        ? 'let the AI file it in the best folder'
        : `let the AI file it in the best of ${joinWords(action.folders.map(folderLabel), 'or')}`;
    case 'reply':
      return replyText(action);
    case 'forward':
      return `forward it to ${action.to || '(no address)'}`;
    case 'trash_after':
      return `move it to the Trash after ${String(action.days)} days`;
  }
}

/**
 * Plain-English description of what a rule does.
 *
 * @param rule - Rule.
 * @param context - Account emails and folder labels.
 * @returns Sentences.
 */
export function describeRule(rule: MailRuleInput, context: DescribeContext): string {
  const where =
    context.accountEmails.length > 0 ? ` arriving in ${joinWords(context.accountEmails)}` : '';
  const when = describeConditions(rule.conditions);
  const subject =
    when === '' ? `Every new mail${where}` : `When a new mail${where} matches: ${when}`;
  const actions = rule.actions.map((action) => actionText(action, context.folderLabel));
  const doing =
    actions.length === 0
      ? 'it is left as it is and the rules below are skipped'
      : `the rule will ${joinWords(actions)}`;
  const off = rule.enabled ? '' : ' This rule is switched off: it does nothing until enabled.';
  return `${subject}, ${doing}. Only the first matching rule runs.${off}`;
}
