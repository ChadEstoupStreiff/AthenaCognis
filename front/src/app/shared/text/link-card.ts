import type { AppLinkKind } from './app-links';

/** Mounts a live preview card into a placeholder; returns its disposer. */
export type LinkCardMount = (host: HTMLElement, href: string, title: string) => () => void;

/** Attribute carrying the link URL on pills and cards (click handling, details loading). */
export const LINK_HREF_ATTRIBUTE = 'data-href';
/** Attribute carrying the card title written in the Markdown. */
const LINK_TITLE_ATTRIBUTE = 'data-title';
/** Selector of preview card placeholders. */
export const LINK_CARD_SELECTOR = `.ac-link-card[${LINK_HREF_ATTRIBUTE}]`;

/**
 * Escape text for HTML content and attribute values.
 *
 * @param text - Raw text.
 * @returns Escaped text.
 */
export function escapeHtml(text: string): string {
  return text
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;');
}

/**
 * Icon tile, title and kind name shared by pills and cards.
 *
 * @param block - CSS block (`ac-link-pill`, `ac-link-card`).
 * @param titleHtml - Title, already escaped or rendered.
 * @param kind - Kind icon and name.
 * @returns HTML.
 */
function headHtml(block: string, titleHtml: string, kind: AppLinkKind): string {
  return (
    `<i class="${kind.icon} ${block}-icon" aria-hidden="true"></i>` +
    `<span class="${block}-text"><span class="${block}-title">${titleHtml}</span>` +
    `<span class="${block}-kind">${escapeHtml(kind.label)}</span></span>`
  );
}

/**
 * Inline pill of an in-app link: icon tile, title and kind.
 *
 * @param href - In-app URL.
 * @param titleHtml - Title, already escaped or rendered.
 * @param kind - Kind icon and name.
 * @returns HTML.
 */
export function linkPillHtml(href: string, titleHtml: string, kind: AppLinkKind): string {
  const url = escapeHtml(href);
  return `<a class="ac-link-pill" href="${url}" ${LINK_HREF_ATTRIBUTE}="${url}">${headHtml('ac-link-pill', titleHtml, kind)}</a>`;
}

/**
 * Placeholder of a link preview card: a plain link (exports) replaced by the live card once mounted.
 *
 * @param href - In-app URL.
 * @param title - Plain title.
 * @returns HTML.
 */
export function linkCardHtml(href: string, title: string): string {
  const url = escapeHtml(href);
  const label = escapeHtml(title === '' ? href : title);
  return `<div class="ac-link-card" ${LINK_HREF_ATTRIBUTE}="${url}" ${LINK_TITLE_ATTRIBUTE}="${escapeHtml(title)}"><a href="${url}">${label}</a></div>`;
}

/**
 * Element of an HTML fragment.
 *
 * @param html - Fragment with one root element.
 * @returns Root element.
 * @throws {Error} When the fragment has no element.
 */
export function htmlElement(html: string): HTMLElement {
  const template = document.createElement('template');
  template.innerHTML = html;
  const element = template.content.firstElementChild;
  if (!(element instanceof HTMLElement)) {
    throw new Error('Empty HTML fragment.');
  }
  return element;
}

/**
 * Mount live cards into every preview card placeholder under a root (the root included).
 *
 * @param root - Rendered Markdown or editor widget.
 * @param mount - Card mounter.
 * @returns Disposers of the mounted cards.
 */
export function mountLinkCards(root: ParentNode, mount: LinkCardMount): (() => void)[] {
  const hosts = root instanceof HTMLElement && root.matches(LINK_CARD_SELECTOR) ? [root] : [];
  hosts.push(...root.querySelectorAll<HTMLElement>(LINK_CARD_SELECTOR));
  return hosts.map((host) =>
    mount(
      host,
      host.getAttribute(LINK_HREF_ATTRIBUTE) ?? '',
      host.getAttribute(LINK_TITLE_ATTRIBUTE) ?? '',
    ),
  );
}
