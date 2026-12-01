/**
 * Signature of a message: its last sign-off line ("Cordialement,", "Best regards"…) or
 * "-- " separator and everything after, hidden behind the "•••" button when enabled.
 */
import { textBefore } from './quoted-text';

/** Line closing a message (hidden with the signature), in common mail languages. */
const SIGN_OFF = new RegExp(
  '^(' +
    [
      // French
      '(bien |très )?cordialement',
      'bien à (vous|toi)',
      'bonne (journée|soirée|fin de journée|semaine|continuation)',
      'belle (journée|soirée)',
      "merci( beaucoup| encore| d['’]avance| par avance)?",
      'amicalement',
      '(bien )?amitiés',
      '(sincères |meilleures )?salutations( distinguées)?',
      'bises',
      'à (bientôt|plus)',
      'a\\+',
      // English
      '(best|kind|warm|warmest|kindest)( regards)?',
      'regards',
      'cheers',
      'thanks( again| in advance| a lot)?',
      'thank you( again| in advance)?',
      'many thanks',
      'sincerely( yours)?',
      'yours( truly| sincerely)?',
      'all the best',
      'best wishes',
      'take care',
      // German, Spanish, Italian
      '(mit )?freundlichen grüßen',
      '(viele|beste|liebe) grüße',
      'saludos( cordiales)?',
      'un saludo',
      'atentamente',
      '(cordiali|distinti) saluti',
      'grazie( mille)?',
    ].join('|') +
    ')\\s*[,.!…]*$',
  'i',
);
/** Signature separator ("-- ", a dashed rule). */
const SEPARATOR = /^(--|-{5,})\s*$/;
/** Longest hidden signature (characters): a longer tail is content, kept visible. */
const MAX_SIGNATURE_CHARS = 1500;
/** Elements ending a line around inline text. */
const BLOCK_TAGS = new Set([
  'ADDRESS',
  'ARTICLE',
  'BLOCKQUOTE',
  'BODY',
  'BR',
  'CENTER',
  'DIV',
  'FOOTER',
  'H1',
  'H2',
  'H3',
  'H4',
  'H5',
  'H6',
  'HEADER',
  'HR',
  'LI',
  'OL',
  'P',
  'PRE',
  'SECTION',
  'TABLE',
  'TD',
  'TH',
  'TR',
  'UL',
]);

/**
 * Whether a line starts a signature (sign-off or separator).
 *
 * @param line - Line.
 * @returns True for a mark.
 */
function isMark(line: string): boolean {
  const flat = line.replace(/\s+/g, ' ').trim();
  return SIGN_OFF.test(flat) || SEPARATOR.test(flat);
}

/**
 * Whether a cut tail is a signature: something after the mark, not too long.
 *
 * @param afterMark - Text after the mark, trimmed.
 * @param hidden - Text from the mark on, trimmed.
 * @returns True when it can be hidden.
 */
function isSignature(afterMark: string, hidden: string): boolean {
  return afterMark !== '' && hidden.length <= MAX_SIGNATURE_CHARS;
}

/** Piece of a body (line or text node) scanned for signature marks. */
interface ScannedPiece {
  /** Sign-off or separator. */
  readonly isMark: boolean;
  /** No text. */
  readonly isBlank: boolean;
}

/**
 * First mark of the last run of marks separated only by blank pieces.
 *
 * @param pieces - Pieces in body order.
 * @returns Index, -1 when no mark.
 */
function lastMarkRun(pieces: readonly ScannedPiece[]): number {
  let start = -1;
  let textSinceMark = true;
  pieces.forEach((piece, index) => {
    if (piece.isMark) {
      start = textSinceMark ? index : start;
      textSinceMark = false;
    } else if (!piece.isBlank) {
      textSinceMark = true;
    }
  });
  return start;
}

/**
 * Line where the signature of a plain text body starts (its last sign-off, or the first
 * of marks only blank lines apart: "Cordialement," then a dashed rule).
 *
 * @param lines - Body lines.
 * @param end - First line after the signature (quote start or line count).
 * @returns Index of the first hidden line, -1 when no signature.
 */
export function signatureStartLine(lines: readonly string[], end: number): number {
  const start = lastMarkRun(
    lines.slice(0, end).map((line) => ({ isMark: isMark(line), isBlank: line.trim() === '' })),
  );
  if (start < 0) {
    return -1;
  }
  const hasText = lines.slice(0, start).some((line) => line.trim() !== '');
  const afterMark = lines
    .slice(start + 1, end)
    .join('\n')
    .trim();
  const hidden = lines.slice(start, end).join('\n').trim();
  return hasText && isSignature(afterMark, hidden) ? start : -1;
}

/**
 * Whether a sibling ends the line: nothing, a line break, a block element, or an inline
 * element whose side facing the text is one of those (`<span><br>Name</span>`).
 *
 * @param node - Sibling, null at the edge of its parent.
 * @param forward - The sibling follows the text, else precedes it.
 * @returns True when the line ends there.
 */
function isLineEdge(node: Node | null, forward: boolean): boolean {
  if (node === null) {
    return true;
  }
  if (!(node instanceof Element)) {
    return false;
  }
  if (BLOCK_TAGS.has(node.tagName)) {
    return true;
  }
  const facing = forward ? node.firstChild : node.lastChild;
  const inner = facing !== null && !isMeaningful(facing) ? neighbour(facing, forward) : facing;
  return inner !== null && isLineEdge(inner, forward);
}

/**
 * Whether a node carries something (not blank text, a comment or an empty inline element).
 *
 * @param node - Node.
 * @returns True when it counts as a neighbour.
 */
function isMeaningful(node: Node): boolean {
  if (!(node instanceof Element)) {
    return node.nodeType === Node.TEXT_NODE && (node.textContent ?? '').trim() !== '';
  }
  const hasImage = node.tagName === 'IMG' || node.querySelector('img') !== null;
  return BLOCK_TAGS.has(node.tagName) || hasImage || node.textContent.trim() !== '';
}

/**
 * Nearest meaningful sibling in a direction.
 *
 * @param node - Node.
 * @param forward - Look at next siblings, else previous ones.
 * @returns Sibling, null when none.
 */
function neighbour(node: Node, forward: boolean): Node | null {
  let current = forward ? node.nextSibling : node.previousSibling;
  while (current !== null && !isMeaningful(current)) {
    current = forward ? current.nextSibling : current.previousSibling;
  }
  return current;
}

/**
 * Whether a text node is alone on its line (inline wrappers like `<b>`, `<span>` allowed).
 *
 * @param node - Text node.
 * @returns True when no other text shares its line.
 */
function isWholeLine(node: Node): boolean {
  let current: Node = node;
  for (;;) {
    if (
      !isLineEdge(neighbour(current, false), false) ||
      !isLineEdge(neighbour(current, true), true)
    ) {
      return false;
    }
    const parent = current.parentElement;
    if (parent === null || BLOCK_TAGS.has(parent.tagName)) {
      return true;
    }
    current = parent;
  }
}

/**
 * Whether a node comes before a boundary (null boundary = end of the body).
 *
 * @param node - Node.
 * @param end - Boundary node, null for none.
 * @returns True when the node precedes it.
 */
function isBefore(node: Node, end: Node | null): boolean {
  return (
    end === null || (end.compareDocumentPosition(node) & Node.DOCUMENT_POSITION_PRECEDING) !== 0
  );
}

/**
 * Signature mark of an HTML body before a boundary (first of its last run of marks).
 *
 * @param document - Parsed body.
 * @param end - Boundary (quote start), null for the end of the body.
 * @returns Mark, null when none.
 */
function lastHtmlMark(document: Document, end: Node | null): Node | null {
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  const nodes: Node[] = [];
  for (
    let node = walker.nextNode();
    node !== null && isBefore(node, end);
    node = walker.nextNode()
  ) {
    nodes.push(node);
  }
  const start = lastMarkRun(
    nodes.map((node) => {
      const text = node.textContent ?? '';
      return { isMark: isMark(text) && isWholeLine(node), isBlank: text.trim() === '' };
    }),
  );
  return nodes[start] ?? null;
}

/**
 * Range from a node to a boundary (null boundary = end of the body).
 *
 * @param document - Parsed body.
 * @param start - First node, included or not.
 * @param included - The start node is in the range.
 * @param end - Boundary, null for the end of the body.
 * @returns Range.
 */
function rangeTo(document: Document, start: Node, included: boolean, end: Node | null): Range {
  const range = document.createRange();
  if (included) {
    range.setStartBefore(start);
  } else {
    range.setStartAfter(start);
  }
  if (end === null) {
    range.setEnd(document.body, document.body.childNodes.length);
  } else {
    range.setEndBefore(end);
  }
  return range;
}

/**
 * Signature of an HTML body: its last sign-off up to the quote (or the end).
 *
 * @param document - Parsed body.
 * @param end - Quote start, null for the end of the body.
 * @returns Range of the signature, null when none.
 */
export function signatureRange(document: Document, end: Node | null): Range | null {
  const mark = lastHtmlMark(document, end);
  if (mark === null || textBefore(mark, document.body) === '') {
    return null;
  }
  const afterMark = rangeTo(document, mark, false, end).toString().trim();
  const range = rangeTo(document, mark, true, end);
  return isSignature(afterMark, range.toString().trim()) ? range : null;
}
