import type { MailCategory } from '@domain/contracts';
import type { MailFilters, TriState } from './mail-filters';

/** Filters typed in the search bar (`from:ann is:unread`), on top of the Filters panel. */
export type TypedFilters = Partial<MailFilters>;

/** Search bar text split into operators and free text. */
export interface ParsedSearch {
  /** Words without an operator (searched in subject, sender and preview). */
  readonly text: string;
  readonly filters: TypedFilters;
  /** Recognized operators as typed, in order (shown as pills). */
  readonly operators: readonly SearchOperator[];
}

/** One recognized operator of the search bar. */
export interface SearchOperator {
  /** Token as typed, e.g. `from:"Ann Lee"`. */
  readonly token: string;
  /** Short label for screen readers, e.g. `From: Ann Lee`. */
  readonly label: string;
  /** Operator name in lower case, e.g. `from`. */
  readonly name: string;
  /** Value without quotes, e.g. `Ann Lee`. */
  readonly value: string;
  /** Typed with a leading `-`. */
  readonly negated: boolean;
}

/** Search bar text cut at the word being typed. */
export interface DraftParts {
  /** Text before the current word (with its trailing space). */
  readonly head: string;
  /** Word under the cursor at the end, e.g. `from:"Ann L` or `inv`. */
  readonly word: string;
}

/** Search bar content once finished operators became pills. */
export interface CommittedDraft {
  readonly operators: readonly SearchOperator[];
  /** Text left in the input. */
  readonly text: string;
}

/** `-key:value`, `key:"quoted value"`, `"quoted words"` or a plain word. */
const TOKEN_PATTERN = /(-?)([a-z]+):("[^"]*"|\S+)|"[^"]*"|\S+/giu;
/** Last word of the text: an operator with an open quote, or the run of non-spaces at the end. */
const LAST_WORD_PATTERN = /(?:^|\s)(-?[a-z]+:"[^"]*|\S*)$/iu;
const DATE_PATTERN = /^\d{4}-\d{2}-\d{2}$/u;
const CATEGORIES: readonly MailCategory[] = ['person', 'newsletter', 'notification'];
const ATTACHMENT_VALUES = new Set(['attachment', 'attachments', 'file', 'files']);
/** Operators whose value is a keyword (matched in any case). */
const KEYWORD_OPERATORS = new Set(['is', 'has', 'category']);

/** Reads one operator value; null when the value is not valid (kept as free text). */
type OperatorReader = (value: string, negated: boolean) => TypedFilters | null;

/**
 * Text operator: any non-negated value.
 *
 * @param field - Filter set.
 * @returns Reader.
 */
function textOperator(field: 'fromText' | 'toText' | 'subjectText'): OperatorReader {
  return (value, negated) => (negated || value === '' ? null : { [field]: value });
}

/**
 * Day operator: `YYYY-MM-DD` only.
 *
 * @param field - Filter set.
 * @returns Reader.
 */
function dateOperator(field: 'since' | 'until'): OperatorReader {
  return (value, negated) => (negated || !DATE_PATTERN.test(value) ? null : { [field]: value });
}

/**
 * Tri-state value of a yes/no operator.
 *
 * @param positive - Value asked for is the "yes" side.
 * @param negated - Operator starts with `-`.
 * @returns `yes` or `no`.
 */
function yesNo(positive: boolean, negated: boolean): TriState {
  return positive !== negated ? 'yes' : 'no';
}

/** Readers per operator name (lower case). */
const OPERATORS: Readonly<Record<string, OperatorReader>> = {
  from: textOperator('fromText'),
  to: textOperator('toText'),
  cc: textOperator('toText'),
  subject: textOperator('subjectText'),
  after: dateOperator('since'),
  since: dateOperator('since'),
  before: dateOperator('until'),
  until: dateOperator('until'),
  is: (value, negated) => {
    if (value !== 'unread' && value !== 'read') {
      return null;
    }
    return { unread: yesNo(value === 'unread', negated) };
  },
  has: (value, negated) =>
    ATTACHMENT_VALUES.has(value) ? { attachments: yesNo(true, negated) } : null,
  category: (value, negated) => {
    const category = CATEGORIES.find((name) => name === value);
    return negated || category === undefined ? null : { category };
  },
};

/** Chip labels per operator name. */
const LABELS: Readonly<Record<string, string>> = {
  from: 'From',
  to: 'To',
  cc: 'To',
  subject: 'Subject',
  after: 'After',
  since: 'After',
  before: 'Before',
  until: 'Before',
  is: 'Is',
  has: 'Has',
  category: 'Category',
};

/**
 * Value without its surrounding quotes.
 *
 * @param raw - Value as typed.
 * @returns Unquoted, trimmed value.
 */
function unquote(raw: string): string {
  const quoted = raw.length >= 2 && raw.startsWith('"') && raw.endsWith('"');
  return (quoted ? raw.slice(1, -1) : raw).trim();
}

/**
 * Read one `key:value` token.
 *
 * @param match - Token match (groups: negation, key, value).
 * @returns Filters and chip, or null when it is not a known, valid operator.
 */
function readOperator(
  match: RegExpMatchArray,
): { filters: TypedFilters; chip: SearchOperator } | null {
  const [token, negation, key, rawValue] = match;
  if (key === undefined || rawValue === undefined) {
    return null;
  }
  const name = key.toLowerCase();
  const reader = OPERATORS[name];
  const value = unquote(rawValue);
  const isNegated = negation === '-';
  const filters = reader?.(KEYWORD_OPERATORS.has(name) ? value.toLowerCase() : value, isNegated);
  if (filters === null || filters === undefined) {
    return null;
  }
  const label = `${isNegated ? 'Not ' : ''}${LABELS[name] ?? name}: ${value}`;
  return { filters, chip: { token, label, name, value, negated: isNegated } };
}

/**
 * Split the search bar text into operators and free text (later operators win).
 *
 * @param input - Text typed in the search bar.
 * @returns Free text, filters and recognized operators.
 */
export function parseSearch(input: string): ParsedSearch {
  const words: string[] = [];
  const operators: SearchOperator[] = [];
  let filters: TypedFilters = {};
  for (const match of input.matchAll(TOKEN_PATTERN)) {
    const operator = readOperator(match);
    if (operator === null) {
      words.push(match[0]);
      continue;
    }
    filters = { ...filters, ...operator.filters };
    operators.push(operator.chip);
  }
  return { text: words.join(' '), filters, operators };
}

/**
 * Filters sent to the backend: the panel's, overridden by the ones typed in the search bar.
 *
 * @param panel - Filters panel.
 * @param typed - Search bar operators.
 * @returns Effective filters.
 */
export function mergeFilters(panel: MailFilters, typed: TypedFilters): MailFilters {
  return { ...panel, ...typed };
}

/**
 * Cut the text at the word being typed (the one suggestions complete).
 *
 * @param text - Input text.
 * @returns Text before the word and the word itself.
 */
export function splitDraft(text: string): DraftParts {
  const match = LAST_WORD_PATTERN.exec(text);
  const word = match?.[1] ?? '';
  return { head: text.slice(0, text.length - word.length), word };
}

/**
 * Turn the finished operators of the input (all but the word being typed) into pills.
 *
 * @param text - Input text.
 * @returns New pills and the text left in the input (unchanged when no operator finished).
 */
export function commitDraft(text: string): CommittedDraft {
  const { head, word } = splitDraft(text);
  const parsed = parseSearch(head);
  if (parsed.operators.length === 0) {
    return { operators: [], text };
  }
  return {
    operators: parsed.operators,
    text: parsed.text === '' ? word : `${parsed.text} ${word}`,
  };
}

/**
 * Search query of pills and input text, as sent to the list.
 *
 * @param operators - Pills.
 * @param text - Input text.
 * @returns Tokens and text joined by spaces.
 */
export function composeQuery(operators: readonly SearchOperator[], text: string): string {
  return [...operators.map((operator) => operator.token), text.trim()]
    .filter((part) => part !== '')
    .join(' ');
}

/**
 * Operator token for a value, quoted when it has spaces.
 *
 * @param name - Operator name with its optional `-`, e.g. `from`.
 * @param value - Value.
 * @returns Token, e.g. `from:"Ann Lee"`.
 */
export function operatorToken(name: string, value: string): string {
  return /\s/u.test(value) ? `${name}:"${value}"` : `${name}:${value}`;
}
