import { matchesSearch, parseQuery, prepareText, type SearchTerm } from './settings-search';

/** Class hiding what the search filters out. */
export const HIDDEN_CLASS = 'ac-search-hidden';
/** Attribute holding hidden search words of an element (and everything inside it). */
export const KEYWORDS_ATTRIBUTE = 'data-keywords';

/** A setting: matched as a whole. */
const UNIT_SELECTOR = '.row, .matrix-row, [data-search-unit]';
/** Titles of a block: shown when anything below them is. */
const HEADING_SELECTOR = 'h3, h4, .subhead';
/** Explanations of a block: shown with it, never matched alone. */
const DECOR_SELECTOR = '.intro, p';
/** Popups and overlays: never hidden (they may be open). */
const OVERLAY_TAG = /dialog|toast|popover|overlay|drawer/i;
/** Attributes whose text counts as the element's (labels of icon buttons and fields). */
const LABEL_ATTRIBUTES = ['aria-label', 'placeholder', 'title', 'ptooltip', KEYWORDS_ATTRIBUTE];

/** Outcome of one filtering pass. */
export interface FilterResult {
  /** Ids of the sections left visible. */
  readonly sections: ReadonlySet<string>;
  /** Settings left visible. */
  readonly matches: number;
}

/** Titles and explanations grouped under one heading of a container. */
interface Block {
  readonly heading: HTMLElement | null;
  readonly decor: HTMLElement[];
  visible: boolean;
}

/**
 * Text of an element for search: content plus labels and hidden keywords of it and its children.
 *
 * @param element - Element.
 * @returns Raw text.
 */
export function searchTextOf(element: Element): string {
  const labelled = [element, ...Array.from(element.querySelectorAll('*'))];
  const labels = labelled.flatMap((node) =>
    LABEL_ATTRIBUTES.map((name) => node.getAttribute(name) ?? '').filter((value) => value !== ''),
  );
  return [element.textContent, ...labels].join(' ');
}

/**
 * Show or hide an element.
 *
 * @param element - Element.
 * @param hidden - Hide it.
 */
function setHidden(element: Element, hidden: boolean): void {
  element.classList.toggle(HIDDEN_CLASS, hidden);
}

/**
 * Whether an element is the section title (`h2`, or the heading bar holding it).
 *
 * @param element - Child of a section.
 * @returns True for the title.
 */
function isSectionTitle(element: Element): boolean {
  return element.tagName === 'H2' || (element.matches('.heading') && !!element.querySelector('h2'));
}

/**
 * Filter one setting or a leaf block (no setting inside).
 *
 * @param element - Element.
 * @param context - Titles and keywords above it.
 * @param terms - Parsed query.
 * @returns True when it stays visible.
 */
function filterLeaf(element: Element, context: string, terms: readonly SearchTerm[]): boolean {
  const visible = matchesSearch(terms, prepareText(`${context} ${searchTextOf(element)}`));
  setHidden(element, !visible);
  return visible;
}

/**
 * Filter a child of a container: a setting, a leaf block or a container of settings.
 *
 * @param element - Child.
 * @param context - Titles and keywords above it.
 * @param terms - Parsed query.
 * @returns True when it stays visible.
 */
function filterChild(element: Element, context: string, terms: readonly SearchTerm[]): boolean {
  if (element.matches(UNIT_SELECTOR) || !element.querySelector(UNIT_SELECTOR)) {
    return filterLeaf(element, context, terms);
  }
  const keywords = element.getAttribute(KEYWORDS_ATTRIBUTE) ?? '';
  const visible = filterContainer(element, `${context} ${keywords}`, terms);
  setHidden(element, !visible);
  return visible;
}

/**
 * Show headings and explanations of the blocks that kept a setting.
 *
 * @param blocks - Blocks of a container.
 */
function revealBlocks(blocks: readonly Block[]): void {
  for (const block of blocks) {
    for (const element of [block.heading, ...block.decor]) {
      if (element !== null) {
        setHidden(element, !block.visible);
      }
    }
  }
}

/**
 * Filter the children of a container, block by block (a heading starts a block).
 *
 * @param container - Container.
 * @param context - Titles and keywords above it.
 * @param terms - Parsed query.
 * @returns True when any child stays visible.
 */
function filterContainer(
  container: Element,
  context: string,
  terms: readonly SearchTerm[],
): boolean {
  let block: Block = { heading: null, decor: [], visible: false };
  const blocks = [block];
  for (const child of Array.from(container.children)) {
    if (isSectionTitle(child) || OVERLAY_TAG.test(child.tagName)) {
      continue;
    }
    if (child.matches(HEADING_SELECTOR)) {
      block = { heading: child as HTMLElement, decor: [], visible: false };
      blocks.push(block);
    } else if (child.matches(DECOR_SELECTOR)) {
      block.decor.push(child as HTMLElement);
    } else {
      const heading = block.heading === null ? '' : searchTextOf(block.heading);
      block.visible = filterChild(child, `${context} ${heading}`, terms) || block.visible;
    }
  }
  revealBlocks(blocks);
  return blocks.some((block) => block.visible);
}

/**
 * Filter a section: its settings first, then, when none matches, with the section's hidden
 * keywords added (a query naming the section's topic shows the whole section).
 *
 * @param section - Section.
 * @param terms - Parsed query.
 * @returns True when the section stays visible.
 */
function filterSection(section: Element, terms: readonly SearchTerm[]): boolean {
  const title = section.querySelector('h2')?.textContent ?? '';
  const keywords = section.getAttribute(KEYWORDS_ATTRIBUTE) ?? '';
  const shown =
    filterContainer(section, title, terms) ||
    (keywords !== '' && filterContainer(section, `${title} ${keywords}`, terms));
  setHidden(section, !shown);
  return shown;
}

/**
 * Show every element hidden by a previous search.
 *
 * @param root - Settings page.
 */
function clearFilter(root: Element): void {
  for (const element of Array.from(root.querySelectorAll(`.${HIDDEN_CLASS}`))) {
    setHidden(element, false);
  }
}

/**
 * Keep only the settings matching a query (with their section and block titles).
 *
 * A setting matches when every query word is found in its text, labels, hidden keywords, or in
 * the titles and keywords of its block and section.
 *
 * @param root - Element holding the `section.group` sections.
 * @param query - Text typed by the user (empty shows everything).
 * @returns Visible sections and number of visible settings.
 */
export function filterSettings(root: Element, query: string): FilterResult {
  const sections = Array.from(root.querySelectorAll('section.group'));
  const terms = parseQuery(query);
  clearFilter(root);
  if (terms.length === 0) {
    return { sections: new Set(sections.map((section) => section.id)), matches: 0 };
  }
  const visible = sections.filter((section) => filterSection(section, terms));
  const matches = visible.reduce(
    (total, section) =>
      total +
      Array.from(section.querySelectorAll(UNIT_SELECTOR)).filter(
        (unit) => !unit.closest(`.${HIDDEN_CLASS}`),
      ).length,
    0,
  );
  return { sections: new Set(visible.map((section) => section.id)), matches };
}
