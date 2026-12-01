/**
 * Body of a message as shown in a card: written text, then the signature and the quoted
 * history, each behind its own "•••" button.
 */
import {
  quoteStart,
  quoteStartLine,
  serializeBody,
  trimTrailing,
  truncateFrom,
} from './quoted-text';
import { signatureRange, signatureStartLine } from './signature';

/** Which parts to detect and which detected parts the reader opened. */
export interface CollapseOptions {
  /** Look for a signature (Settings → Mail → Collapse signatures). */
  readonly signature: boolean;
  /** The signature is shown. */
  readonly showSignature: boolean;
  /** The quoted history is shown. */
  readonly showQuote: boolean;
}

/** Body with its hidden parts removed. */
export interface CollapsedBody {
  /** Shown body. */
  readonly main: string;
  /** A signature was found (its button is shown). */
  readonly hasSignature: boolean;
  /** A quoted history was found (its button is shown). */
  readonly hasQuote: boolean;
}

/**
 * Collapse a plain text body.
 *
 * @param text - Plain text body.
 * @param options - Parts to detect and to show.
 * @returns Shown text and the parts found.
 */
export function collapseText(text: string, options: CollapseOptions): CollapsedBody {
  const lines = text.split(/\r?\n/);
  const quote = quoteStartLine(lines);
  const end = quote < 0 ? lines.length : quote;
  const signature = options.signature ? signatureStartLine(lines, end) : -1;
  const found = { hasSignature: signature >= 0, hasQuote: quote >= 0 };
  const hideSignature = found.hasSignature && !options.showSignature;
  const hideQuote = found.hasQuote && !options.showQuote;
  if (!hideSignature && !hideQuote) {
    return { main: text, ...found };
  }
  const shown = [
    ...lines.slice(0, hideSignature ? signature : end),
    ...(hideQuote ? [] : lines.slice(end)),
  ];
  return { main: shown.join('\n').trimEnd(), ...found };
}

/**
 * Collapse an HTML body.
 *
 * @param html - HTML body.
 * @param options - Parts to detect and to show.
 * @returns Shown HTML and the parts found.
 */
export function collapseHtml(html: string, options: CollapseOptions): CollapsedBody {
  const document = new DOMParser().parseFromString(html, 'text/html');
  const quote = quoteStart(document.body);
  const signature = options.signature ? signatureRange(document, quote) : null;
  const found = { hasSignature: signature !== null, hasQuote: quote !== null };
  const hideSignature = signature !== null && !options.showSignature;
  const hideQuote = quote !== null && !options.showQuote;
  if (!hideSignature && !hideQuote) {
    return { main: html, ...found };
  }
  if (hideSignature) {
    signature.deleteContents();
  }
  if (hideQuote) {
    truncateFrom(quote, document.body);
  }
  trimTrailing(document.body);
  return { main: serializeBody(document), ...found };
}
