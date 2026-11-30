import type {
  MailSender,
  MailCondition,
  MailConditionGroup,
  MailConditionNode,
  MailConditionType,
  MailRuleAction,
  MailRuleActionType,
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
      return { type, subject: '', body: '' };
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
