import type { MailAddressSuggestion } from '@domain/contracts';
import { operatorToken } from './mail-search-query';

/** What a suggestion completes. */
export type SuggestionKind = 'operator' | 'address' | 'value' | 'history';

/** One row of the search bar dropdown. */
export interface SearchSuggestion {
  readonly kind: SuggestionKind;
  /** Operator shown before the label, e.g. `from:` (empty for history). */
  readonly prefix: string;
  /** Main text, e.g. `Amazon.fr`. */
  readonly label: string;
  /** Secondary text on the right, e.g. the address. */
  readonly detail: string;
  /** Replacement of the word being typed (the whole query for history). */
  readonly insert: string;
  /** The insert is a finished operator (becomes a pill); false = keep typing its value. */
  readonly commits: boolean;
  /** Name drawn as an initials avatar, null for none. */
  readonly avatar: string | null;
}

/** Address operator being typed, e.g. `from:ama`. */
export interface AddressContext {
  /** `from`, `to` or `cc`. */
  readonly name: string;
  /** Typed part of the value (may be empty). */
  readonly value: string;
}

/** Operator offered while no operator is typed yet. */
interface OperatorHelp {
  readonly insert: string;
  readonly description: string;
}

/** Operators suggested in display order. */
const OPERATOR_HELP: readonly OperatorHelp[] = [
  { insert: 'from:', description: 'Emails from a sender' },
  { insert: 'to:', description: 'Emails sent to an address' },
  { insert: 'subject:', description: 'Subject contains' },
  { insert: 'is:', description: 'Read or unread' },
  { insert: 'has:attachment', description: 'With attachments' },
  { insert: 'after:', description: 'On or after a day' },
  { insert: 'before:', description: 'On or before a day' },
  { insert: 'category:', description: 'Person, newsletter or notification' },
];

/** Fixed values per keyword operator: [value, description]. */
const KEYWORD_VALUES: Readonly<Record<string, readonly (readonly [string, string])[]>> = {
  is: [
    ['unread', 'Unread mail'],
    ['read', 'Read mail'],
  ],
  has: [['attachment', 'With attachments']],
  category: [
    ['person', 'Mail from people'],
    ['newsletter', 'Newsletters'],
    ['notification', 'Notifications'],
  ],
};

type DayOffsets = readonly (readonly [number, string])[];
const WEEK_DAYS = 7;
const MONTH_DAYS = 30;

/** Days back offered by `after:`: [days back, description]. */
const AFTER_OFFSETS: DayOffsets = [
  [0, 'Today'],
  [WEEK_DAYS, 'Last 7 days'],
  [MONTH_DAYS, 'Last 30 days'],
];
/** Days back offered by `before:`. */
const BEFORE_OFFSETS: DayOffsets = [
  [0, 'Up to today'],
  [WEEK_DAYS, 'Older than a week'],
  [MONTH_DAYS, 'Older than a month'],
];
/** Day offsets per date operator. */
const DATE_OFFSETS: Readonly<Record<string, DayOffsets>> = {
  after: AFTER_OFFSETS,
  since: AFTER_OFFSETS,
  before: BEFORE_OFFSETS,
  until: BEFORE_OFFSETS,
};

const ADDRESS_PATTERN = /^(from|to|cc):"?([^"]*)$/iu;
const OPERATOR_VALUE_PATTERN = /^(-?)([a-z]+):(.*)$/iu;
const HISTORY_LIMIT = 3;
/** Most rows shown at once. */
export const MAX_SUGGESTIONS = 8;
const PAD_WIDTH = 2;

/**
 * Local day as `YYYY-MM-DD`.
 *
 * @param day - Date.
 * @returns ISO day.
 */
export function isoDay(day: Date): string {
  const month = String(day.getMonth() + 1).padStart(PAD_WIDTH, '0');
  const date = String(day.getDate()).padStart(PAD_WIDTH, '0');
  return `${String(day.getFullYear())}-${month}-${date}`;
}

/**
 * Address operator being typed, if any.
 *
 * @param word - Word under the cursor.
 * @returns Operator and typed value, null when the word is not `from:`, `to:` or `cc:`.
 */
export function addressContext(word: string): AddressContext | null {
  const match = ADDRESS_PATTERN.exec(word);
  if (match === null) {
    return null;
  }
  return { name: (match[1] ?? '').toLowerCase(), value: match[2] ?? '' };
}

/**
 * Rows for addresses seen in mail.
 *
 * @param context - Address operator being typed.
 * @param addresses - Matching addresses, most frequent first.
 * @returns One row per address.
 */
export function addressSuggestions(
  context: AddressContext,
  addresses: readonly MailAddressSuggestion[],
): SearchSuggestion[] {
  return addresses.map((address) => ({
    kind: 'address',
    prefix: `${context.name}:`,
    label: address.name || address.email,
    detail: address.email,
    insert: operatorToken(context.name, address.email),
    commits: true,
    avatar: address.name || address.email,
  }));
}

/**
 * Rows for operators whose name starts with the word.
 *
 * @param word - Word under the cursor (no colon yet).
 * @returns Matching operators.
 */
function operatorSuggestions(word: string): SearchSuggestion[] {
  const negation = word.startsWith('-') ? '-' : '';
  const prefix = word.slice(negation.length).toLowerCase();
  return OPERATOR_HELP.filter((help) => help.insert.startsWith(prefix)).map((help) => ({
    kind: 'operator',
    prefix: '',
    label: `${negation}${help.insert}`,
    detail: help.description,
    insert: `${negation}${help.insert}`,
    commits: !help.insert.endsWith(':'),
    avatar: null,
  }));
}

/**
 * Candidate values of a keyword or date operator.
 *
 * @param name - Operator name in lower case.
 * @param today - Current day.
 * @returns [value, description] pairs.
 */
function operatorValues(name: string, today: Date): readonly (readonly [string, string])[] {
  const keywords = KEYWORD_VALUES[name];
  if (keywords !== undefined) {
    return keywords;
  }
  return (DATE_OFFSETS[name] ?? []).map(([daysBack, description]) => {
    const day = new Date(today.getFullYear(), today.getMonth(), today.getDate() - daysBack);
    return [isoDay(day), description] as const;
  });
}

/**
 * Rows for the values of the operator being typed (`is:un`, `after:`).
 *
 * @param word - Word under the cursor.
 * @param today - Current day (date shortcuts).
 * @returns Matching values, empty for free-text operators.
 */
function valueSuggestions(word: string, today: Date): SearchSuggestion[] {
  const match = OPERATOR_VALUE_PATTERN.exec(word);
  if (match === null) {
    return [];
  }
  const [, negation = '', rawName = '', typed = ''] = match;
  const name = rawName.toLowerCase();
  const operator = `${negation}${name}`;
  return operatorValues(name, today)
    .filter(([value]) => value.startsWith(typed.toLowerCase()))
    .map(([value, description]) => ({
      kind: 'value',
      prefix: `${operator}:`,
      label: value,
      detail: description,
      insert: `${operator}:${value}`,
      commits: true,
      avatar: null,
    }));
}

/**
 * Rows for past searches containing the query.
 *
 * @param history - Past searches, newest first.
 * @param query - Whole current query.
 * @returns Up to {@link HISTORY_LIMIT} rows.
 */
function historySuggestions(history: readonly string[], query: string): SearchSuggestion[] {
  const needle = query.trim().toLowerCase();
  return history
    .filter((entry) => entry.toLowerCase() !== needle && entry.toLowerCase().includes(needle))
    .slice(0, HISTORY_LIMIT)
    .map((entry) => ({
      kind: 'history',
      prefix: '',
      label: entry,
      detail: 'Recent search',
      insert: entry,
      commits: true,
      avatar: null,
    }));
}

/**
 * Rows known without asking the backend (address rows are added by the caller).
 *
 * @param word - Word under the cursor.
 * @param draft - Text of the input (operators are offered at its start or while typing one).
 * @param query - Whole current query with pills (history matching).
 * @param history - Past searches, newest first.
 * @param today - Current day.
 * @returns Rows in display order, at most {@link MAX_SUGGESTIONS}.
 */
export function localSuggestions(
  word: string,
  draft: string,
  query: string,
  history: readonly string[],
  today: Date,
): SearchSuggestion[] {
  if (word.includes(':')) {
    return valueSuggestions(word, today).slice(0, MAX_SUGGESTIONS);
  }
  const operators = word === '' && draft.trim() !== '' ? [] : operatorSuggestions(word);
  return [...historySuggestions(history, query), ...operators].slice(0, MAX_SUGGESTIONS);
}
