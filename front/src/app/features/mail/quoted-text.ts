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
/** HTML line break splitting a block into lines. */
const LINE_BREAK = /<br\b[^>]*>/i;
/** Elements removed from the end of the kept HTML when they are left empty. */
const TRAILING_FILLER = new Set(['BR', 'HR']);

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
 * Line where the quoted history of a plain text body starts.
 *
 * @param lines - Body lines.
 * @returns Index, -1 when no history (or nothing written before it).
 */
export function quoteStartLine(lines: readonly string[]): number {
  const trimmed = lines.map((line) => line.trim());
  const start = trimmed.findIndex((_, index) => startsQuote(trimmed, index));
  const hasText = trimmed.slice(0, Math.max(start, 0)).some((line) => line !== '');
  return start > 0 && hasText ? start : -1;
}

/**
 * Text of an element before its first `<br>` (plain text quote rendered as HTML lines).
 *
 * @param element - Block element.
 * @returns First line, whitespace collapsed.
 */
function firstLine(element: Element): string {
  const [head] = element.innerHTML.split(LINE_BREAK);
  const scratch = element.ownerDocument.createElement('div');
  scratch.innerHTML = head ?? '';
  return scratch.textContent.replace(/\s+/g, ' ').trim();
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
    ATTRIBUTION.test(firstLine(element)) ||
    SEPARATOR.test(flat) ||
    (FROM_HEADER.test(flat) && SUBJECT_ANYWHERE.test(flat))
  );
}

/**
 * First element where the quoted history starts (any position).
 *
 * @param body - Parsed body.
 * @returns Element, null when none.
 */
function firstQuoteElement(body: HTMLElement): Element | null {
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
 * Remove everything after a node and everything after its ancestors (the node is kept).
 *
 * @param node - Last kept node.
 * @param body - Document body (kept).
 */
function truncateAfter(node: Node, body: HTMLElement): void {
  let current: Node | null = node;
  while (current !== null && current !== body) {
    while (current.nextSibling !== null) {
      current.nextSibling.remove();
    }
    current = current.parentNode;
  }
}

/**
 * Remove a node, everything after it, and everything after its ancestors.
 *
 * @param node - First removed node.
 * @param body - Document body (kept).
 */
export function truncateFrom(node: Node, body: HTMLElement): void {
  truncateAfter(node, body);
  node.parentNode?.removeChild(node);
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
export function trimTrailing(parent: Element): void {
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
 * Text before a node, whitespace trimmed.
 *
 * @param node - Node.
 * @param body - Document body.
 * @returns Text from the start of the body to the node.
 */
export function textBefore(node: Node, body: HTMLElement): string {
  const range = body.ownerDocument.createRange();
  range.setStart(body, 0);
  range.setEndBefore(node);
  return range.toString().trim();
}

/**
 * Element where the quoted history of an HTML body starts.
 *
 * @param body - Parsed body.
 * @returns Element, null when no history (or nothing written before it).
 */
export function quoteStart(body: HTMLElement): Element | null {
  const start = firstQuoteElement(body);
  return start !== null && textBefore(start, body) !== '' ? start : null;
}

/**
 * HTML of a parsed body, its `<style>` elements kept.
 *
 * @param document - Parsed mail document.
 * @returns Styles then body HTML.
 */
export function serializeBody(document: Document): string {
  const styles = Array.from(document.head.querySelectorAll('style'))
    .map((style) => style.outerHTML)
    .join('');
  return styles + document.body.innerHTML;
}
