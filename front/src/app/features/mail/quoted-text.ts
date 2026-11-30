/**
 * Quoted history of a reply ("On … wrote:", Outlook "From: … Subject:" blocks, `>` lines):
 * detected so the feed shows only the new text, the rest behind a "•••" button.
 */

/** Attribution line opening a quote, in the languages mail clients write. */
const ATTRIBUTION =
  /^(on|le|am|el|il|op)\b[\s\S]{0,400}(wrote|a écrit|schrieb|escribió|ha scritto|schreef)\s*:?\s*$/i;
/** First line of a forwarded / original message separator. */
const SEPARATOR =
  /^-{2,}\s*(original message|message d'origine|ursprüngliche nachricht|mensaje original)\s*-{2,}\s*$/i;
/** Header line starting an Outlook quoted block. */
const FROM_HEADER = /^\*?(from|de|von|da)\s*\*?\s*:/i;
/** Header line found a few lines after FROM_HEADER. */
const OTHER_HEADER = /^\*?(subject|objet|betreff|asunto|oggetto|sent|envoyé|date|to|à)\s*\*?\s*:/i;
const HEADER_WINDOW = 6;
/** Subject header inside a flattened Outlook header block (`<br>` leave no line break). */
const SUBJECT_ANYWHERE = /(subject|objet|betreff|asunto|oggetto)\s*\*?\s*:/i;
/** Subjects of forwarded mail: the quoted part is the content, never hidden. */
const FORWARD_SUBJECT = /^\s*(fwd?|tr|wg|rv|i)\s*:/i;
/** Elements quote containers of common mail clients. */
const QUOTE_SELECTORS = [
  'blockquote[type="cite"]',
  '.gmail_quote',
  '.gmail_extra',
  '#divRplyFwdMsg',
  '#appendonsend',
  '.moz-cite-prefix',
  '.yahoo_quoted',
  '[name="messageReplySection"]',
  '#mail-editor-reference-message-container',
  '.OutlookMessageHeader',
].join(',');
/** Block elements whose own text may be an attribution or a header block. */
const BLOCK_SELECTOR = 'p,div,span,font,td,blockquote,section';
/** Elements removed from the end of the kept HTML when they are left empty. */
const TRAILING_FILLER = new Set(['BR', 'HR']);

/** Body split into the new text and the quoted history. */
export interface QuoteSplit {
  /** Text without the quoted history. */
  readonly main: string;
  /** Some history was cut. */
  readonly hasQuote: boolean;
}

/**
 * Whether a subject is a forward (its quoted part is the content).
 *
 * @param subject - Subject.
 * @returns True for "Fwd:", "TR:"…
 */
export function isForward(subject: string): boolean {
  return FORWARD_SUBJECT.test(subject);
}

/**
 * Whether lines starting at an index are an Outlook header block (From, then Subject/Date…).
 *
 * @param lines - Trimmed lines.
 * @param index - Candidate From line.
 * @returns True when a header block starts there.
 */
function isHeaderBlock(lines: readonly string[], index: number): boolean {
  if (!FROM_HEADER.test(lines[index] ?? '')) {
    return false;
  }
  return lines.slice(index + 1, index + 1 + HEADER_WINDOW).some((line) => OTHER_HEADER.test(line));
}

/**
 * Whether every non-empty line from an index on is `>` quoted.
 *
 * @param lines - Trimmed lines.
 * @param index - First quoted line.
 * @returns True when only quoted lines follow.
 */
function onlyQuotedAfter(lines: readonly string[], index: number): boolean {
  return lines.slice(index).every((line) => line === '' || line.startsWith('>'));
}

/**
 * Whether a line (joined with the next one: wrapped attributions) opens a quote.
 *
 * @param lines - Trimmed lines.
 * @param index - Line index.
 * @returns True when the quote starts at that line.
 */
function startsQuote(lines: readonly string[], index: number): boolean {
  const line = lines[index] ?? '';
  const withNext = `${line} ${lines[index + 1] ?? ''}`;
  return (
    ATTRIBUTION.test(line) ||
    (line !== '' && ATTRIBUTION.test(withNext)) ||
    SEPARATOR.test(line) ||
    isHeaderBlock(lines, index) ||
    (line.startsWith('>') && onlyQuotedAfter(lines, index))
  );
}

/**
 * Cut the quoted history of a plain text body.
 *
 * @param text - Plain text body.
 * @returns New text and whether history was cut (kept whole when nothing is left).
 */
export function splitQuotedText(text: string): QuoteSplit {
  const lines = text.split(/\r?\n/);
  const trimmed = lines.map((line) => line.trim());
  const start = trimmed.findIndex((_, index) => startsQuote(trimmed, index));
  if (start <= 0) {
    return { main: text, hasQuote: false };
  }
  const main = lines.slice(0, start).join('\n').trimEnd();
  return main.trim() === '' ? { main: text, hasQuote: false } : { main, hasQuote: true };
}

/**
 * Whether an element's own text opens a quote (attribution or Outlook header block).
 *
 * @param element - Block element.
 * @returns True when the quote starts at it.
 */
function isQuoteStartBlock(element: Element): boolean {
  const flat = element.textContent.replace(/\s+/g, ' ').trim();
  return (
    ATTRIBUTION.test(flat) ||
    SEPARATOR.test(flat) ||
    (FROM_HEADER.test(flat) && SUBJECT_ANYWHERE.test(flat))
  );
}

/**
 * First element where the quoted history starts.
 *
 * @param body - Parsed body.
 * @returns Element, null when none.
 */
function quoteStart(body: HTMLElement): Element | null {
  const container = body.querySelector(QUOTE_SELECTORS);
  const blocks = Array.from(body.querySelectorAll(BLOCK_SELECTOR));
  const block = blocks.find((element) => isQuoteStartBlock(element)) ?? null;
  if (container === null || block === null) {
    return container ?? block;
  }
  return container.compareDocumentPosition(block) & Node.DOCUMENT_POSITION_FOLLOWING
    ? container
    : block;
}

/**
 * Remove a node, everything after it, and everything after its ancestors.
 *
 * @param node - First removed node.
 * @param body - Document body (kept).
 */
function truncateFrom(node: Node, body: HTMLElement): void {
  let current: Node | null = node;
  while (current !== null && current !== body) {
    while (current.nextSibling !== null) {
      current.nextSibling.remove();
    }
    const parent: Node | null = current.parentNode;
    if (current === node) {
      current.parentNode?.removeChild(current);
    }
    current = parent;
  }
}

/**
 * Whether a node at the end of the body is blank (whitespace, line break, rule, empty block).
 *
 * @param node - Last child.
 * @returns True when it can be dropped.
 */
function isBlankTail(node: ChildNode): boolean {
  if (!(node instanceof Element)) {
    return node.nodeType === Node.TEXT_NODE && (node.textContent ?? '').trim() === '';
  }
  if (TRAILING_FILLER.has(node.tagName)) {
    return true;
  }
  const hasImage = node.tagName === 'IMG' || node.querySelector('img') !== null;
  return !hasImage && node.textContent.trim() === '';
}

/**
 * Drop blank nodes left at the end of an element, at every depth.
 *
 * @param parent - Element whose tail is cleaned.
 */
function trimTrailing(parent: Element): void {
  let last = parent.lastChild;
  while (last !== null && isBlankTail(last)) {
    last.remove();
    last = parent.lastChild;
  }
  if (last instanceof Element) {
    trimTrailing(last);
  }
}

/**
 * Cut the quoted history of an HTML body.
 *
 * @param html - HTML body.
 * @returns New HTML and whether history was cut (kept whole when no text is left).
 */
export function splitQuotedHtml(html: string): QuoteSplit {
  const document = new DOMParser().parseFromString(html, 'text/html');
  const start = quoteStart(document.body);
  if (start === null) {
    return { main: html, hasQuote: false };
  }
  truncateFrom(start, document.body);
  trimTrailing(document.body);
  if (document.body.textContent.trim() === '') {
    return { main: html, hasQuote: false };
  }
  const styles = Array.from(document.head.querySelectorAll('style'))
    .map((style) => style.outerHTML)
    .join('');
  return { main: styles + document.body.innerHTML, hasQuote: true };
}
