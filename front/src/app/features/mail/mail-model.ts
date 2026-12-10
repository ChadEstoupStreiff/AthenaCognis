import { colorForName, readableTextColor } from '@domain/color';
import type { MailDetail, MailSummary, MailView, SenderFlag } from '@domain/contracts';

/** Label and icon of a mailbox view. */
export interface ViewMeta {
  readonly view: MailView;
  readonly label: string;
  readonly icon: string;
  readonly hint: string;
}

/** Default view: VIP senders and contacts. */
export const PRIORITY_VIEW: ViewMeta = {
  view: 'priority',
  label: 'Priority',
  icon: 'pi pi-star',
  hint: 'VIP senders and people from your contacts',
};

/** Mail of blocked senders (listed with Senders and Drafts, apart from the mailbox views). */
export const BLOCKED_VIEW: ViewMeta = {
  view: 'blocked',
  label: 'Blocked',
  icon: 'pi pi-ban',
  hint: 'Blocked senders',
};

/** Every mailbox view, in sidebar order. */
export const VIEW_META: readonly ViewMeta[] = [
  {
    view: 'all',
    label: 'All mail',
    icon: 'pi pi-envelope',
    hint: 'Everything received but blocked',
  },
  { view: 'pinned', label: 'Pinned', icon: 'pi pi-thumbtack', hint: 'Mail you pinned' },
  PRIORITY_VIEW,
  { view: 'inbox', label: 'People', icon: 'pi pi-inbox', hint: 'Mail written by people' },
  {
    view: 'others',
    label: 'Low priority',
    icon: 'pi pi-megaphone',
    hint: 'Newsletters, notifications, muted senders',
  },
  { view: 'unread', label: 'Unread', icon: 'pi pi-circle-fill', hint: 'Everything unread' },
  { view: 'flagged', label: 'Flagged', icon: 'pi pi-flag', hint: 'Flagged on the server' },
  { view: 'sent', label: 'Sent', icon: 'pi pi-send', hint: 'Mail you sent' },
  BLOCKED_VIEW,
];

/** Label, icon and hint of a sender flag. */
export interface FlagMeta {
  readonly flag: SenderFlag;
  readonly label: string;
  readonly icon: string;
  readonly hint: string;
}

/** Sender flags, in display order. */
export const FLAG_META: readonly FlagMeta[] = [
  { flag: 'vip', label: 'VIP', icon: 'pi pi-star-fill', hint: 'Always in Priority' },
  { flag: 'normal', label: 'Normal', icon: 'pi pi-user', hint: 'Default treatment' },
  { flag: 'muted', label: 'Muted', icon: 'pi pi-volume-off', hint: 'Arrives read, low priority' },
  { flag: 'blocked', label: 'Blocked', icon: 'pi pi-ban', hint: 'Hidden from every view' },
];

const REPLY_PREFIX = /^re:/i;
const RESET_TIME = /^([01]\d|2[0-3]):([0-5]\d)$/;
const DEFAULT_RESET_HOURS = 4;
const FORWARD_PREFIX = /^(fwd?|tr):/i;
const ADDRESS_SEPARATOR = /[,;\s]+/;
const TIME_FORMAT = new Intl.DateTimeFormat(undefined, { hour: '2-digit', minute: '2-digit' });
const DAY_FORMAT = new Intl.DateTimeFormat(undefined, { day: 'numeric', month: 'short' });
const YEAR_FORMAT = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' });
const QUOTE_DATE_OPTIONS: Intl.DateTimeFormatOptions = {
  dateStyle: 'medium',
  timeStyle: 'short',
};

/**
 * Split a typed recipient list.
 *
 * @param value - Addresses separated by commas, semicolons or spaces.
 * @returns Addresses containing `@`.
 */
export function splitAddresses(value: string): string[] {
  return value
    .split(ADDRESS_SEPARATOR)
    .map((part) => part.trim())
    .filter((part) => part.includes('@'));
}

/**
 * Prefix a subject with "Re:" once.
 *
 * @param subject - Original subject.
 * @returns Reply subject.
 */
export function replySubject(subject: string): string {
  const trimmed = subject.trim();
  return REPLY_PREFIX.test(trimmed) ? trimmed : `Re: ${trimmed}`;
}

/**
 * Display name of a sender.
 *
 * @param mail - Message.
 * @returns Name, or the address when unnamed.
 */
export function senderLabel(mail: Pick<MailSummary, 'sender_name' | 'sender_email'>): string {
  return mail.sender_name.trim() === '' ? mail.sender_email : mail.sender_name;
}

/**
 * Quote the original message below a reply.
 *
 * @param mail - Replied message.
 * @returns Quoted text.
 */
export function quoteBody(mail: MailDetail): string {
  const date = mailDateTime(mail.date);
  const quoted = mail.body_text
    .split('\n')
    .map((line) => `> ${line}`)
    .join('\n');
  return `On ${date}, ${senderLabel(mail)} wrote:\n${quoted}`;
}

/**
 * Parse a backend date (naive UTC).
 *
 * @param value - ISO date without zone.
 * @returns Date.
 */
export function utcDate(value: string): Date {
  return new Date(value.endsWith('Z') ? value : `${value}Z`);
}

/**
 * Start of the current activity day: today at the reset time, or yesterday before it.
 *
 * @param resetTime - Activity reset time, `HH:MM` (invalid: 04:00).
 * @param now - Reference time.
 * @returns Local moment the activity day began.
 */
export function activityDayStart(resetTime: string, now: Date = new Date()): Date {
  const match = RESET_TIME.exec(resetTime);
  const hours = match ? Number(match[1]) : DEFAULT_RESET_HOURS;
  const minutes = match ? Number(match[2]) : 0;
  const start = new Date(now.getFullYear(), now.getMonth(), now.getDate(), hours, minutes);
  if (start > now) {
    start.setDate(start.getDate() - 1);
  }
  return start;
}

/**
 * Whether a message is flagged for the current activity day (flags reset daily).
 *
 * @param mail - Message.
 * @param resetTime - Activity reset time, `HH:MM`.
 * @param now - Reference time.
 * @returns True when flagged since the last reset.
 */
export function isActivityToday(
  mail: Pick<MailSummary, 'activity_flagged_at'>,
  resetTime: string,
  now: Date = new Date(),
): boolean {
  const flaggedAt = mail.activity_flagged_at;
  return flaggedAt !== null && utcDate(flaggedAt) >= activityDayStart(resetTime, now);
}

/**
 * Short list date: time today, day and month this year, full date otherwise.
 *
 * @param value - Backend date (naive UTC).
 * @param now - Reference time.
 * @returns Label.
 */
export function mailTime(value: string, now: Date = new Date()): string {
  const date = utcDate(value);
  if (date.toDateString() === now.toDateString()) {
    return TIME_FORMAT.format(date);
  }
  return date.getFullYear() === now.getFullYear()
    ? DAY_FORMAT.format(date)
    : YEAR_FORMAT.format(date);
}

/**
 * Full date and time of an opened mail.
 *
 * @param value - Backend date (naive UTC).
 * @returns Label.
 */
export function mailDateTime(value: string): string {
  return utcDate(value).toLocaleString(undefined, QUOTE_DATE_OPTIONS);
}

const DAY_MS = 86_400_000;

/**
 * Whole days before a Trash item is removed for good.
 *
 * @param trashedAt - Deletion time, naive UTC.
 * @param retentionDays - Days items stay in the Trash.
 * @param now - Reference time.
 * @returns Days left, 0 when due at the next purge.
 */
export function trashDaysLeft(
  trashedAt: string,
  retentionDays: number,
  now: Date = new Date(),
): number {
  const purgeAt = utcDate(trashedAt).getTime() + retentionDays * DAY_MS;
  return Math.max(0, Math.ceil((purgeAt - now.getTime()) / DAY_MS));
}

const HTML_TAG = /<\/?[a-z][a-z0-9]*(\s[^>]*)?\/?>/i;
/**
 * Tell whether a signature is written in HTML.
 *
 * @param signature - Account signature.
 * @returns True when it holds an HTML tag.
 */
export function isHtmlSignature(signature: string): boolean {
  return HTML_TAG.test(signature);
}

const RECIPIENT_JOINER = ', ';
const NAME_PART_SEPARATOR = /[._+-]+/;

/**
 * Readable name guessed from an address ("jean.dupont@x.org" → "Jean Dupont").
 *
 * @param email - Address.
 * @returns Capitalized words of the local part.
 */
export function formatEmailName(email: string): string {
  return (email.split('@')[0] ?? '')
    .split(NAME_PART_SEPARATOR)
    .filter((part) => part !== '')
    .map((part) => `${part.charAt(0).toUpperCase()}${part.slice(1).toLowerCase()}`)
    .join(' ');
}

/**
 * Pill text of a recipient: People name (else a name guessed from the address) and address.
 *
 * @param email - Address.
 * @param contactName - Name of the matching People contact, empty when none.
 * @returns "Name <email>".
 */
export function recipientLabel(email: string, contactName: string): string {
  const name = contactName.trim() || formatEmailName(email);
  return name === '' ? email : `${name} <${email}>`;
}

/**
 * People contact names by lowercase address.
 *
 * @param contacts - Contacts (their `emails`, else their email field split into addresses).
 * @returns Map address → name.
 */
export function contactNames(
  contacts: readonly {
    readonly name: string;
    readonly email: string | null;
    readonly emails?: readonly string[];
  }[],
): Map<string, string> {
  return new Map(
    contacts.flatMap((contact) =>
      (contact.emails ?? splitAddresses(contact.email ?? '')).map((email): [string, string] => [
        email.toLowerCase(),
        contact.name,
      ]),
    ),
  );
}

/**
 * Move the addresses of typed text into the recipient list (no duplicates).
 *
 * @param recipients - Recipients already added.
 * @param draft - Text typed in the field.
 * @returns New recipients and the text left (parts without "@").
 */
export function commitDraft(
  recipients: readonly string[],
  draft: string,
): { readonly recipients: string[]; readonly rest: string } {
  const parts = draft.split(ADDRESS_SEPARATOR).filter((part) => part !== '');
  const known = new Set(recipients.map((email) => email.toLowerCase()));
  const added = [...recipients];
  for (const part of parts.filter((value) => value.includes('@'))) {
    if (!known.has(part.toLowerCase())) {
      known.add(part.toLowerCase());
      added.push(part);
    }
  }
  return { recipients: added, rest: parts.filter((value) => !value.includes('@')).join(' ') };
}

/**
 * Join recipients into the field value sent to the server.
 *
 * @param recipients - Addresses.
 * @returns Comma separated list.
 */
export function joinRecipients(recipients: readonly string[]): string {
  return recipients.join(RECIPIENT_JOINER);
}

/**
 * Name shown in a list row: the sender, or the recipients of sent mail.
 *
 * @param mail - Message.
 * @returns Label.
 */
export function listName(
  mail: Pick<MailSummary, 'sender_name' | 'sender_email' | 'mailbox' | 'recipients'>,
): string {
  if (mail.mailbox !== 'sent') {
    return senderLabel(mail);
  }
  return mail.recipients.trim() === '' ? '(no recipient)' : `To: ${mail.recipients}`;
}

/** One address of a header. */
export interface MailAddress {
  readonly name: string;
  readonly email: string;
}

const ANGLE_ADDRESS = /^(.*)<([^>]+)>\s*$/;

/**
 * Split an address header on commas outside quotes and angle brackets.
 *
 * @param header - e.g. `"Doe, Ann" <a@x.org>, b@x.org`.
 * @returns Raw entries.
 */
function splitHeader(header: string): string[] {
  const entries: string[] = [];
  let current = '';
  let quoted = false;
  let angle = false;
  for (const char of header) {
    if (char === '"') {
      quoted = !quoted;
    } else if (char === '<') {
      angle = true;
    } else if (char === '>') {
      angle = false;
    }
    if (char === ',' && !quoted && !angle) {
      entries.push(current);
      current = '';
    } else {
      current += char;
    }
  }
  entries.push(current);
  return entries.map((entry) => entry.trim()).filter((entry) => entry !== '');
}

/**
 * Parse an address header (To, Cc) into names and emails.
 *
 * @param header - Header value.
 * @returns Addresses, in order.
 */
export function parseAddressList(header: string): MailAddress[] {
  return splitHeader(header).map((entry) => {
    const match = ANGLE_ADDRESS.exec(entry);
    if (match === null) {
      return { name: '', email: entry };
    }
    const name = (match[1] ?? '').trim().replace(/^"(.*)"$/, '$1');
    return { name, email: (match[2] ?? '').trim() };
  });
}

/** Recipients of a reply. */
export interface ReplyRecipients {
  readonly to: string[];
  readonly cc: string[];
}

/**
 * Add addresses not seen yet (case-insensitive), skipping the user's own.
 *
 * @param target - Addresses kept so far (mutated).
 * @param seen - Lowercase addresses already used or excluded (mutated).
 * @param emails - Addresses to add, in order.
 */
function addUnseen(target: string[], seen: Set<string>, emails: readonly string[]): void {
  for (const email of emails) {
    const key = email.trim().toLowerCase();
    if (key.includes('@') && !seen.has(key)) {
      seen.add(key);
      target.push(email.trim());
    }
  }
}

/**
 * Reply to everyone: sender and To in To, Cc kept in Cc, the user's own addresses left out.
 *
 * @param original - Replied message.
 * @param ownEmails - Addresses of the user's accounts.
 * @returns To and Cc (To falls back to the sender when only the user was in it).
 */
export function replyRecipients(
  original: Pick<MailDetail, 'sender_email' | 'recipients' | 'cc'>,
  ownEmails: readonly string[],
): ReplyRecipients {
  const seen = new Set(ownEmails.map((email) => email.toLowerCase()));
  const to: string[] = [];
  const cc: string[] = [];
  const emailsOf = (header: string): string[] =>
    parseAddressList(header).map((address) => address.email);
  addUnseen(to, seen, [original.sender_email, ...emailsOf(original.recipients)]);
  addUnseen(cc, seen, emailsOf(original.cc));
  return { to: to.length > 0 ? to : [original.sender_email], cc };
}

/**
 * Reply to the sender only (the To of the user's own sent mail, so a sent mail answers its recipients).
 *
 * @param original - Replied message.
 * @param ownEmails - Addresses of the user's accounts.
 * @returns To with the sender, Cc empty.
 */
export function replySenderRecipients(
  original: Pick<MailDetail, 'sender_email' | 'recipients'>,
  ownEmails: readonly string[],
): ReplyRecipients {
  const own = new Set(ownEmails.map((email) => email.toLowerCase()));
  if (!own.has(original.sender_email.trim().toLowerCase())) {
    return { to: [original.sender_email.trim()], cc: [] };
  }
  const to: string[] = [];
  addUnseen(
    to,
    own,
    parseAddressList(original.recipients).map((address) => address.email),
  );
  return { to: to.length > 0 ? to : [original.sender_email], cc: [] };
}

/**
 * Prefix a subject with "Fwd:" once.
 *
 * @param subject - Original subject.
 * @returns Forward subject.
 */
export function forwardSubject(subject: string): string {
  const trimmed = subject.trim();
  return FORWARD_PREFIX.test(trimmed) ? trimmed : `Fwd: ${trimmed}`;
}

/**
 * Forwarded message block: original headers, then the original text.
 *
 * @param mail - Forwarded message.
 * @returns Block placed below the new text.
 */
export function forwardBody(mail: MailDetail): string {
  const date = mailDateTime(mail.date);
  const from =
    mail.sender_name === '' ? mail.sender_email : `${mail.sender_name} <${mail.sender_email}>`;
  const headers = [
    '---------- Forwarded message ----------',
    `From: ${from}`,
    `Date: ${date}`,
    `Subject: ${mail.subject}`,
    `To: ${mail.recipients}`,
    ...(mail.cc === '' ? [] : [`Cc: ${mail.cc}`]),
  ];
  return `${headers.join('\n')}\n\n${mail.body_text}`;
}

const INITIALS_COUNT = 2;

/**
 * Conversation badge of a listed message: shown for discussions between several people.
 *
 * @param mail - Listed message.
 * @returns Message count, null when no badge.
 */
export function threadBadge(
  mail: Pick<MailSummary, 'thread_count' | 'thread_participants'>,
): number | null {
  const count = mail.thread_count ?? 1;
  return count > 1 && (mail.thread_participants ?? 1) > 1 ? count : null;
}

/**
 * Avatar initials of a name or address.
 *
 * @param name - Display name or address.
 * @returns Up to two upper-case letters.
 */
export function initialsOf(name: string): string {
  return name
    .replace(/@.*/, '')
    .split(/[\s._-]+/)
    .filter(Boolean)
    .slice(0, INITIALS_COUNT)
    .map((word) => word[0]?.toUpperCase() ?? '')
    .join('');
}

/**
 * Short "to" line of a message: recipient names, addresses when unnamed.
 *
 * @param header - To header.
 * @returns Names joined by commas.
 */
export function recipientNames(header: string): string {
  return parseAddressList(header)
    .map((address) => address.name || address.email)
    .join(', ');
}

/** Background and text colors of an initials avatar. */
export interface AvatarColors {
  readonly background: string;
  readonly color: string;
}

/**
 * Avatar colors of a sender.
 *
 * @param name - Name or address.
 * @returns Background and readable text color.
 */
export function avatarColorsOf(name: string): AvatarColors {
  const background = colorForName(name);
  return { background, color: readableTextColor(background) };
}
