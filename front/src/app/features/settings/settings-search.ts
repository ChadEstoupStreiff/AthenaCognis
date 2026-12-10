/** Query word with every spelling that counts as a hit. */
export interface SearchTerm {
  /** Normalized word typed by the user. */
  readonly word: string;
  /** Word and its singular form: matched with typo tolerance. */
  readonly spellings: readonly string[];
  /** Synonyms (phrases allowed): matched only as typed. */
  readonly synonyms: readonly string[];
}

/** Text prepared once for matching. */
export interface SearchText {
  /** Normalized text, with a leading space so word starts are found with `' ' + word`. */
  readonly text: string;
  /** Its distinct words. */
  readonly words: readonly string[];
}

/** Shortest word compared with typo tolerance (shorter words must match exactly). */
const FUZZY_MIN_LENGTH = 5;
/** Word length from which two typos are tolerated. */
const TWO_TYPOS_LENGTH = 7;
/** Shortest word read as a plural ("bus", "gas" stay as typed). */
const PLURAL_MIN_LENGTH = 4;
/** Plural ending of words ending in "y" ("summaries"). */
const IES_PLURAL = 'ies';

/**
 * Words a query word also stands for: settings are often named differently than users think.
 *
 * Keys are normalized single words; values are matched as substrings of the settings text.
 */
const SYNONYMS: Readonly<Record<string, readonly string[]>> = {
  ai: ['model', 'provider', 'routing', 'llm'],
  llm: ['ai', 'model', 'provider'],
  gpt: ['openai', 'chatgpt'],
  chatgpt: ['openai'],
  anthropic: ['claude'],
  model: ['ai routing', 'provider', 'ollama'],
  engine: ['ai routing', 'provider', 'model'],
  key: ['api key', 'token'],
  apikey: ['api key'],
  token: ['tokens', 'api key'],
  cost: ['max tokens', 'budget', 'usage'],
  price: ['max tokens', 'budget', 'usage'],
  bill: ['max tokens', 'budget', 'usage'],
  limit: ['max tokens', 'budget', 'limit'],
  budget: ['max tokens'],
  dark: ['theme'],
  light: ['theme'],
  mode: ['theme'],
  color: ['theme', 'accent', 'tone'],
  colour: ['theme', 'accent', 'tone', 'color'],
  zoom: ['text size'],
  size: ['text size'],
  font: ['text size'],
  appearance: ['theme', 'font', 'accent'],
  login: ['authentication', 'password', 'passkey', 'sign in'],
  signin: ['authentication', 'password', 'passkey', 'sign in'],
  logout: ['sign out'],
  security: ['authentication', 'password', 'passkey', 'https'],
  session: ['cookie', 'signed in', 'devices'],
  email: ['mail'],
  inbox: ['mail'],
  imap: ['mail', 'account'],
  smtp: ['mail', 'account'],
  alert: ['notification', 'reminder'],
  push: ['notification', 'endpoint'],
  ntfy: ['endpoint'],
  webhook: ['endpoint'],
  telegram: ['endpoint'],
  discord: ['endpoint'],
  reminder: ['notification', 'timing'],
  briefing: ['digest'],
  morning: ['digest'],
  ocr: ['text in images'],
  scan: ['text in images', 'ocr'],
  caption: ['image captions', 'describes images'],
  whisper: ['transcription'],
  speech: ['transcription'],
  audio: ['transcription'],
  voice: ['transcription'],
  video: ['transcription'],
  rag: ['retrieval', 'index'],
  embedding: ['retrieval', 'index', 'semantic'],
  vector: ['retrieval', 'index', 'semantic'],
  remote: ['remote access', 'tailscale'],
  vpn: ['remote access', 'tailscale'],
  phone: ['remote access', 'on your phone'],
  mobile: ['remote access', 'on your phone'],
  calendar: ['time'],
  hours: ['time', 'daily target'],
  kanban: ['boards', 'task cards'],
  task: ['boards', 'task cards', 'reminder'],
  paper: ['research'],
  article: ['research', 'papers'],
  openalex: ['research', 'papers'],
  language: ['language', 'adapt to content'],
  translate: ['language'],
  prompt: ['instruction', 'about me', 'presets'],
  instruction: ['instruction', 'answer style'],
  tone: ['answer style', 'background tone'],
  style: ['answer style', 'theme'],
  menu: ['sidebar'],
  nav: ['sidebar'],
  navigation: ['sidebar'],
  local: ['ollama', 'local'],
  usage: ['tokens usage', 'telemetry'],
  stats: ['telemetry', 'tokens usage'],
  analytics: ['telemetry'],
  privacy: ['telemetry'],
  delete: ['trash', 'remove', 'retention'],
  thumbnail: ['preview'],
  summary: ['summaries', 'summarization'],
  summarize: ['summaries'],
  chat: ['assistant'],
  conversation: ['assistant'],
  label: ['tags'],
  device: ['signed in devices', 'device name'],
};

/**
 * Lowercase, strip accents and punctuation, collapse spaces.
 *
 * @param text - Raw text.
 * @returns Normalized text.
 */
export function normalizeText(text: string): string {
  return text
    .normalize('NFD')
    .replace(/\p{Diacritic}/gu, '')
    .toLowerCase()
    .replace(/[^\p{L}\p{N}]+/gu, ' ')
    .trim();
}

/**
 * Prepare a text for {@link matchesSearch}.
 *
 * @param raw - Raw text.
 * @returns Normalized text and its words.
 */
export function prepareText(raw: string): SearchText {
  const text = normalizeText(raw);
  return { text: ` ${text}`, words: [...new Set(text.split(' ').filter((word) => word !== ''))] };
}

/**
 * Singular form of an English plural (good enough for setting names).
 *
 * @param word - Normalized word.
 * @returns Word without its plural ending, or itself.
 */
function singular(word: string): string {
  if (word.length > PLURAL_MIN_LENGTH && word.endsWith(IES_PLURAL)) {
    return `${word.slice(0, -IES_PLURAL.length)}y`;
  }
  const isPlural = word.length >= PLURAL_MIN_LENGTH && word.endsWith('s') && !word.endsWith('ss');
  return isPlural ? word.slice(0, -1) : word;
}

/**
 * Split a query into words, each with its singular form and synonyms.
 *
 * @param query - Text typed by the user.
 * @returns Terms that must all match (empty query = no term).
 */
export function parseQuery(query: string): SearchTerm[] {
  const words = [
    ...new Set(
      normalizeText(query)
        .split(' ')
        .filter((word) => word !== ''),
    ),
  ];
  return words.map((word) => {
    const base = singular(word);
    const spellings = [...new Set([word, base])];
    const synonyms = [...(SYNONYMS[word] ?? []), ...(SYNONYMS[base] ?? [])];
    return { word, spellings, synonyms: [...new Set(synonyms)] };
  });
}

/**
 * Cell of a distance table row (missing cells are infinitely far).
 *
 * @param row - Table row.
 * @param index - Column.
 * @returns Value.
 */
function cell(row: readonly number[], index: number): number {
  return row[index] ?? Number.POSITIVE_INFINITY;
}

/**
 * Optimal string alignment distance (edits and adjacent swaps), stopped above a limit.
 *
 * @param left - First word.
 * @param right - Second word.
 * @param limit - Largest distance of interest.
 * @returns Distance, or `limit + 1` when larger.
 */
export function editDistance(left: string, right: string, limit: number): number {
  if (Math.abs(left.length - right.length) > limit) {
    return limit + 1;
  }
  let before: number[] = [];
  let previous = Array.from({ length: right.length + 1 }, (_, index) => index);
  for (let row = 1; row <= left.length; row++) {
    const current = [row];
    for (let col = 1; col <= right.length; col++) {
      const cost = left[row - 1] === right[col - 1] ? 0 : 1;
      let best = Math.min(
        cell(previous, col) + 1,
        cell(current, col - 1) + 1,
        cell(previous, col - 1) + cost,
      );
      const swapped =
        row > 1 && col > 1 && left[row - 1] === right[col - 2] && left[row - 2] === right[col - 1];
      if (swapped) {
        best = Math.min(best, cell(before, col - 2) + 1);
      }
      current.push(best);
    }
    if (Math.min(...current) > limit) {
      return limit + 1;
    }
    before = previous;
    previous = current;
  }
  return Math.min(cell(previous, right.length), limit + 1);
}

/**
 * Whether a typed word is a misspelling of a word or of its beginning.
 *
 * @param typed - Typed word (at least {@link FUZZY_MIN_LENGTH} letters).
 * @param word - Word of the settings text.
 * @returns True when close enough.
 */
function isNear(typed: string, word: string): boolean {
  const limit = typed.length >= TWO_TYPOS_LENGTH ? 2 : 1;
  if (word.length < typed.length - limit) {
    return false;
  }
  const start = word.slice(0, typed.length);
  return editDistance(typed, start, limit) <= limit || editDistance(typed, word, limit) <= limit;
}

/**
 * Whether a text has a word starting with a word or phrase ("rout" finds "routing").
 *
 * @param prefix - Normalized word or phrase.
 * @param text - Prepared text.
 * @returns True on a hit.
 */
function hasPrefix(prefix: string, text: SearchText): boolean {
  return text.text.includes(` ${prefix}`);
}

/**
 * Whether a typed spelling appears in a text, typos tolerated when long enough.
 *
 * @param spelling - Normalized word.
 * @param text - Prepared text.
 * @returns True on a hit.
 */
function hasSpelling(spelling: string, text: SearchText): boolean {
  if (hasPrefix(spelling, text)) {
    return true;
  }
  return spelling.length >= FUZZY_MIN_LENGTH && text.words.some((word) => isNear(spelling, word));
}

/**
 * Whether a text holds one term: one of its spellings or synonyms.
 *
 * @param term - Query term.
 * @param text - Prepared text.
 * @returns True on a hit.
 */
function hasTerm(term: SearchTerm, text: SearchText): boolean {
  return (
    term.spellings.some((spelling) => hasSpelling(spelling, text)) ||
    term.synonyms.some((synonym) => hasPrefix(synonym, text))
  );
}

/**
 * Whether a text holds every term of a query.
 *
 * @param terms - Parsed query.
 * @param text - Prepared text.
 * @returns True when all terms match (always for no term).
 */
export function matchesSearch(terms: readonly SearchTerm[], text: SearchText): boolean {
  return terms.every((term) => hasTerm(term, text));
}
