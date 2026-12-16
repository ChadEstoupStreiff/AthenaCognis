import { syntaxTree } from '@codemirror/language';
import { type EditorState, type Extension, Facet, Prec, type Range } from '@codemirror/state';
import {
  Decoration,
  type DecorationSet,
  EditorView,
  ViewPlugin,
  type ViewUpdate,
  WidgetType,
} from '@codemirror/view';
import type { SyntaxNodeRef } from '@lezer/common';
import { type AppLinkKind, appLinkKind } from '../text/app-links';
import {
  escapeHtml,
  htmlElement,
  LINK_HREF_ATTRIBUTE,
  type LinkCardMount,
  linkCardHtml,
  linkPillHtml,
} from '../text/link-card';
import { imageSource } from '../text/markdown';

const HEADING_NODE = /^(?:ATX|Setext)Heading([1-6])$/;
const INLINE_STYLES: Readonly<Record<string, string>> = {
  Emphasis: 'cm-lp-em',
  StrongEmphasis: 'cm-lp-strong',
  InlineCode: 'cm-lp-code',
  Strikethrough: 'cm-lp-strike',
};
const BLOCK_STYLES: Readonly<Record<string, string>> = {
  Blockquote: 'cm-lp-quote',
  FencedCode: 'cm-lp-codeblock',
};
const TASK_CHECKED = '[x]';
const TASK_UNCHECKED = '[ ]';
const BULLET = '•';
const IMAGE_ESTIMATED_HEIGHT = 200;
const IMAGE_PATTERN = /^!\[([^\]]*)\]\(([^)\s]+)/;
const SAFE_IMAGE_URL = /^(https?:|\/|data:image\/)/i;

const HIDE = Decoration.replace({});
const LINK_SELECTOR = '.cm-lp-link';
const CARD_SELECTOR = '.ac-link-card';
const PILL_SELECTOR = '.ac-link-pill';
const PRIMARY_BUTTON = 0;

/** Called with the URL of a rendered link the user clicked. */
export type LinkOpener = (href: string) => void;

/** Bullet shown in place of `-`, `*` or `+`. */
class BulletWidget extends WidgetType {
  /**
   * Render the bullet.
   *
   * @returns Element.
   */
  toDOM(): HTMLElement {
    const bullet = document.createElement('span');
    bullet.className = 'cm-lp-bullet';
    bullet.textContent = BULLET;
    return bullet;
  }

  /**
   * Bullets are interchangeable.
   *
   * @returns Always `true`.
   */
  override eq(): boolean {
    return true;
  }
}

/** Clickable checkbox shown in place of `[ ]` / `[x]`. */
class TaskWidget extends WidgetType {
  /**
   * @param checked - Whether the task is done.
   */
  constructor(private readonly checked: boolean) {
    super();
  }

  /**
   * Same state renders the same checkbox.
   *
   * @param other - Other widget.
   * @returns Whether both are equal.
   */
  override eq(other: TaskWidget): boolean {
    return other.checked === this.checked;
  }

  /**
   * Render the checkbox; a click toggles the marker in the document.
   *
   * @param view - Editor.
   * @returns Element.
   */
  toDOM(view: EditorView): HTMLElement {
    const box = document.createElement('input');
    box.type = 'checkbox';
    box.className = 'cm-lp-task';
    box.checked = this.checked;
    box.addEventListener('mousedown', (event) => {
      event.preventDefault();
      const from = view.posAtDOM(box);
      view.dispatch({
        changes: {
          from,
          to: from + TASK_CHECKED.length,
          insert: this.checked ? TASK_UNCHECKED : TASK_CHECKED,
        },
      });
    });
    return box;
  }

  /**
   * The checkbox handles its own clicks.
   *
   * @returns Always `true`.
   */
  override ignoreEvent(): boolean {
    return true;
  }
}

/** Horizontal rule shown in place of `---`. */
class RuleWidget extends WidgetType {
  /**
   * Render the rule.
   *
   * @returns Element.
   */
  toDOM(): HTMLElement {
    const rule = document.createElement('span');
    rule.className = 'cm-lp-rule';
    return rule;
  }

  /**
   * Rules are interchangeable.
   *
   * @returns Always `true`.
   */
  override eq(): boolean {
    return true;
  }
}

/** Image shown in place of `![alt](url)`. */
class ImageWidget extends WidgetType {
  /**
   * @param source - URL to load.
   * @param alt - Alternative text.
   */
  constructor(
    private readonly source: string,
    private readonly alt: string,
  ) {
    super();
  }

  /**
   * Same image renders the same element.
   *
   * @param other - Other widget.
   * @returns Whether both are equal.
   */
  override eq(other: ImageWidget): boolean {
    return other.source === this.source && other.alt === this.alt;
  }

  /**
   * Estimated height before the image loads.
   *
   * @returns Pixels.
   */
  override get estimatedHeight(): number {
    return IMAGE_ESTIMATED_HEIGHT;
  }

  /**
   * Render the image; the editor remeasures once it loads.
   *
   * @param view - Editor.
   * @returns Element.
   */
  toDOM(view: EditorView): HTMLElement {
    const image = document.createElement('img');
    image.className = 'cm-lp-image';
    image.alt = this.alt;
    image.src = this.source;
    image.addEventListener('load', () => {
      view.requestMeasure();
    });
    return image;
  }
}

/** Mounter of live link preview cards, provided by the editor host. */
const linkCardMount = Facet.define<LinkCardMount, LinkCardMount | null>({
  combine: (mounts) => mounts[0] ?? null,
});

/** Disposers of mounted cards and their resize observers, by widget element. */
const mountedCards = new WeakMap<HTMLElement, () => void>();

/** In-app link rendered as a pill (`[title](/in-app/link)`) or a preview card (`![…](…)`). */
class AppLinkWidget extends WidgetType {
  /**
   * @param href - In-app URL.
   * @param title - Link text.
   * @param kind - Kind icon and name.
   * @param card - Preview card instead of a pill.
   */
  constructor(
    private readonly href: string,
    private readonly title: string,
    private readonly kind: AppLinkKind,
    private readonly card: boolean,
  ) {
    super();
  }

  /**
   * Same link renders the same element.
   *
   * @param other - Other widget.
   * @returns Whether both are equal.
   */
  override eq(other: AppLinkWidget): boolean {
    return other.href === this.href && other.title === this.title && other.card === this.card;
  }

  /**
   * Render the pill, or mount the live card (the editor remeasures when it resizes).
   *
   * @param view - Editor.
   * @returns Element.
   */
  toDOM(view: EditorView): HTMLElement {
    if (!this.card) {
      return htmlElement(linkPillHtml(this.href, escapeHtml(this.title), this.kind));
    }
    const card = htmlElement(linkCardHtml(this.href, this.title));
    const mount = view.state.facet(linkCardMount);
    if (mount === null) {
      return card;
    }
    const dispose = mount(card, this.href, this.title);
    const observer = new ResizeObserver(() => {
      view.requestMeasure();
    });
    observer.observe(card);
    mountedCards.set(card, () => {
      observer.disconnect();
      dispose();
    });
    return card;
  }

  /**
   * Destroy a mounted card.
   *
   * @param dom - Widget element.
   */
  override destroy(dom: HTMLElement): void {
    mountedCards.get(dom)?.();
    mountedCards.delete(dom);
  }

  /**
   * Clicks reach the editor's link handler.
   *
   * @returns `false`.
   */
  override ignoreEvent(): boolean {
    return false;
  }
}

/**
 * Whether a selection end sits strictly inside a range.
 *
 * @param state - Editor state.
 * @param from - Start.
 * @param to - End.
 * @returns `true` when the cursor is inside.
 */
function hasCursorInside(state: EditorState, from: number, to: number): boolean {
  return state.selection.ranges.some(
    (range) => (range.from > from && range.from < to) || (range.to > from && range.to < to),
  );
}

/** Decorations collected while walking the syntax tree. */
class DecorationCollector {
  readonly ranges: Range<Decoration>[] = [];
  /** Hidden or replaced syntax: the cursor jumps over it. */
  readonly atomic: Range<Decoration>[] = [];

  /**
   * @param state - Editor state.
   */
  constructor(readonly state: EditorState) {}

  /**
   * Hide a range (with the following space when `withSpace` is set).
   *
   * @param from - Start.
   * @param to - End.
   * @param withSpace - Also hide one trailing space.
   */
  hide(from: number, to: number, withSpace = false): void {
    const end = withSpace && this.state.sliceDoc(to, to + 1) === ' ' ? to + 1 : to;
    if (end > from) {
      this.replace(HIDE.range(from, end));
    }
  }

  /**
   * Replace a range with a widget.
   *
   * @param from - Start.
   * @param to - End.
   * @param widget - Widget.
   */
  widget(from: number, to: number, widget: WidgetType): void {
    this.replace(Decoration.replace({ widget }).range(from, to));
  }

  /**
   * Add a replacing decoration.
   *
   * @param range - Decoration range.
   */
  private replace(range: Range<Decoration>): void {
    this.ranges.push(range);
    this.atomic.push(range);
  }

  /**
   * Style a range.
   *
   * @param from - Start.
   * @param to - End.
   * @param className - CSS class.
   */
  mark(from: number, to: number, className: string): void {
    if (to > from) {
      this.ranges.push(Decoration.mark({ class: className }).range(from, to));
    }
  }

  /**
   * Style every line of a range.
   *
   * @param from - Start.
   * @param to - End.
   * @param className - CSS class.
   */
  lines(from: number, to: number, className: string): void {
    const decoration = Decoration.line({ class: className });
    const last = this.state.doc.lineAt(to).number;
    for (let line = this.state.doc.lineAt(from).number; line <= last; line += 1) {
      this.ranges.push(decoration.range(this.state.doc.line(line).from));
    }
  }

  /**
   * Text of a range.
   *
   * @param from - Start.
   * @param to - End.
   * @returns Text.
   */
  text(from: number, to: number): string {
    return this.state.sliceDoc(from, to);
  }
}

/**
 * Widget of a Markdown image: preview card for in-app items and files (`/f/…`), image otherwise
 * (pasted images are `/raw/…` URLs).
 *
 * @param alt - Alternative text (card title).
 * @param href - URL as written.
 * @returns Widget, or `null` for unsafe URLs.
 */
function imageWidget(alt: string, href: string): WidgetType | null {
  const kind = appLinkKind(href);
  if (kind !== null) {
    return new AppLinkWidget(href, alt, kind, true);
  }
  const source = imageSource(href);
  return SAFE_IMAGE_URL.test(source) ? new ImageWidget(source, alt) : null;
}

/**
 * Render a Markdown image node as an image or a link preview card.
 *
 * @param collector - Collector.
 * @param node - `Image` node.
 */
function renderImage(collector: DecorationCollector, node: SyntaxNodeRef): void {
  const match = IMAGE_PATTERN.exec(collector.text(node.from, node.to));
  const widget = match === null ? null : imageWidget(match[1] ?? '', match[2] ?? '');
  if (widget !== null) {
    collector.widget(node.from, node.to, widget);
  }
}

/**
 * Show a list marker as a bullet (hidden in front of a task checkbox).
 *
 * @param collector - Collector.
 * @param node - `ListMark` node.
 */
function renderListMark(collector: DecorationCollector, node: SyntaxNodeRef): void {
  if (node.node.nextSibling?.name === 'Task') {
    collector.hide(node.from, node.to, true);
    return;
  }
  if (node.node.parent?.parent?.name === 'BulletList') {
    collector.widget(node.from, node.to, new BulletWidget());
  }
}

/**
 * Pill of a `Link` node pointing into the app.
 *
 * @param collector - Collector.
 * @param link - `Link` node.
 * @returns Widget, or `null` for other links.
 */
function appLinkPill(collector: DecorationCollector, link: SyntaxNodeRef): AppLinkWidget | null {
  const url = link.node.getChild('URL');
  const marks = link.node.getChildren('LinkMark');
  const close = marks[1];
  if (url === null || close === undefined) {
    return null;
  }
  const href = collector.text(url.from, url.to);
  const kind = appLinkKind(href);
  return kind === null
    ? null
    : new AppLinkWidget(href, collector.text(link.from + 1, close.from), kind, false);
}

/** Renders the syntax of one node type. */
type SyntaxRenderer = (collector: DecorationCollector, node: SyntaxNodeRef) => void;

/**
 * Renderer hiding a mark, optionally only inside a given parent.
 *
 * @param withSpace - Also hide one trailing space.
 * @param parent - Required parent node name.
 * @returns Renderer.
 */
function hideMark(withSpace: boolean, parent?: string): SyntaxRenderer {
  return (collector, node) => {
    if (parent === undefined || node.node.parent?.name === parent) {
      collector.hide(node.from, node.to, withSpace);
    }
  };
}

const SYNTAX_RENDERERS: Readonly<Record<string, SyntaxRenderer>> = {
  HeaderMark: hideMark(true),
  QuoteMark: hideMark(true),
  EmphasisMark: hideMark(false),
  StrikethroughMark: hideMark(false),
  CodeMark: hideMark(false),
  LinkMark: hideMark(false, 'Link'),
  URL: hideMark(false, 'Link'),
  LinkTitle: hideMark(false, 'Link'),
  Image: renderImage,
  ListMark: renderListMark,
  TaskMarker: (collector, node) => {
    const checked = collector.text(node.from, node.to).toLowerCase() === TASK_CHECKED;
    collector.widget(node.from, node.to, new TaskWidget(checked));
  },
  HorizontalRule: (collector, node) => {
    collector.widget(node.from, node.to, new RuleWidget());
  },
};

/**
 * Hide or replace Markdown syntax of a node (a link being edited keeps its syntax visible).
 *
 * @param collector - Collector.
 * @param node - Node.
 * @returns `false` to skip the node's children.
 */
function renderSyntax(collector: DecorationCollector, node: SyntaxNodeRef): boolean {
  if (node.name === 'Link') {
    if (hasCursorInside(collector.state, node.from, node.to)) {
      return false;
    }
    const pill = appLinkPill(collector, node);
    if (pill !== null) {
      collector.widget(node.from, node.to, pill);
      return false;
    }
  }
  SYNTAX_RENDERERS[node.name]?.(collector, node);
  return node.name !== 'Image';
}

/**
 * Whether a link is shown as a pill (in-app link the cursor is not editing).
 *
 * @param collector - Collector.
 * @param link - `Link` node.
 * @returns `true` for pills.
 */
function isRenderedPill(collector: DecorationCollector, link: SyntaxNodeRef): boolean {
  return (
    !hasCursorInside(collector.state, link.from, link.to) && appLinkPill(collector, link) !== null
  );
}

/**
 * Style a node.
 *
 * @param collector - Collector.
 * @param node - Node.
 */
function renderStyle(collector: DecorationCollector, node: SyntaxNodeRef): void {
  const heading = HEADING_NODE.exec(node.name);
  if (heading !== null) {
    collector.lines(node.from, node.to, `cm-lp-heading cm-lp-h${heading[1] ?? ''}`);
    return;
  }
  const block = BLOCK_STYLES[node.name];
  if (block !== undefined) {
    collector.lines(node.from, node.to, block);
    return;
  }
  const inline = INLINE_STYLES[node.name];
  if (inline !== undefined) {
    collector.mark(node.from, node.to, inline);
  } else if (node.name === 'Link' && !isRenderedPill(collector, node)) {
    collector.mark(node.from, node.to, 'cm-lp-link');
  } else if (node.name === 'CodeInfo') {
    collector.mark(node.from, node.to, 'cm-lp-codeinfo');
  }
}

/** Decorations of the visible part of the document. */
interface LivePreviewDecorations {
  /** Every decoration. */
  readonly all: DecorationSet;
  /** Hidden or replaced syntax. */
  readonly atomic: DecorationSet;
}

/**
 * Decorations of the visible part of the document.
 *
 * @param view - Editor.
 * @returns Decorations.
 */
function buildDecorations(view: EditorView): LivePreviewDecorations {
  const collector = new DecorationCollector(view.state);
  const tree = syntaxTree(view.state);
  for (const { from, to } of view.visibleRanges) {
    tree.iterate({
      from,
      to,
      enter: (node) => {
        renderStyle(collector, node);
        return renderSyntax(collector, node);
      },
    });
  }
  return {
    all: Decoration.set(collector.ranges, true),
    atomic: Decoration.set(collector.atomic, true),
  };
}

/** Keeps the decorations in step with text, selection, viewport and parsing. */
const livePreviewPlugin = ViewPlugin.fromClass(
  class {
    decorations: LivePreviewDecorations;

    /**
     * @param view - Editor.
     */
    constructor(view: EditorView) {
      this.decorations = buildDecorations(view);
    }

    /**
     * Rebuild on relevant changes.
     *
     * @param update - View update.
     */
    update(update: ViewUpdate): void {
      const reparsed = syntaxTree(update.startState) !== syntaxTree(update.state);
      if (update.docChanged || update.selectionSet || update.viewportChanged || reparsed) {
        this.decorations = buildDecorations(update.view);
      }
    }
  },
  { decorations: (plugin) => plugin.decorations.all },
);

/** The cursor steps over hidden syntax instead of landing inside it. */
const atomicSyntax = EditorView.atomicRanges.of(
  (view) => view.plugin(livePreviewPlugin)?.decorations.atomic ?? Decoration.none,
);

/**
 * URL of the rendered link at a document position, unless the cursor is editing it.
 *
 * @param state - Editor state.
 * @param position - Document position.
 * @returns URL, or `null`.
 */
export function linkUrlAt(state: EditorState, position: number): string | null {
  for (let node = syntaxTree(state).resolveInner(position, 1); ; node = node.parent) {
    if (node.name === 'Link') {
      const url = node.getChild('URL');
      if (url === null || hasCursorInside(state, node.from, node.to)) {
        return null;
      }
      return state.sliceDoc(url.from, url.to);
    }
    if (node.parent === null) {
      return null;
    }
  }
}

/**
 * URL of the link or pill under a click target.
 *
 * @param view - Editor.
 * @param target - Clicked element.
 * @returns URL, or `null`.
 */
function clickedUrl(view: EditorView, target: Element): string | null {
  const pill = target.closest(PILL_SELECTOR);
  if (pill !== null) {
    return pill.getAttribute(LINK_HREF_ATTRIBUTE);
  }
  const link = target.closest(LINK_SELECTOR);
  return link === null ? null : linkUrlAt(view.state, view.posAtDOM(link));
}

/**
 * Put the cursor inside an Alt-clicked pill so its Markdown shows for editing.
 *
 * @param view - Editor.
 * @param target - Clicked element.
 * @returns Whether a pill was clicked.
 */
function editPill(view: EditorView, target: Element): boolean {
  const pill = target.closest(PILL_SELECTOR);
  if (pill === null) {
    return false;
  }
  view.dispatch({ selection: { anchor: view.posAtDOM(pill) + 1 } });
  view.focus();
  return true;
}

/**
 * Open rendered links and pills on a plain click (Alt-click edits a pill's Markdown); preview
 * cards handle their own clicks.
 *
 * @param open - Link opener.
 * @returns Extension.
 */
function clickableLinks(open: LinkOpener): Extension {
  return EditorView.domEventHandlers({
    mousedown: (event, view) => {
      const target = event.target;
      if (event.button !== PRIMARY_BUTTON || !(target instanceof Element)) {
        return false;
      }
      if (target.closest(CARD_SELECTOR) !== null) {
        return true;
      }
      if (event.altKey) {
        const editing = editPill(view, target);
        if (editing) {
          event.preventDefault();
        }
        return editing;
      }
      const href = clickedUrl(view, target);
      if (href === null) {
        return false;
      }
      event.preventDefault();
      open(href);
      return true;
    },
    click: (event) => {
      const target = event.target;
      if (target instanceof Element && target.closest(PILL_SELECTOR) !== null) {
        event.preventDefault();
        return true;
      }
      return false;
    },
  });
}

const MONOSPACE = "ui-monospace, 'SF Mono', Menlo, Consolas, monospace";

/** Document-like look: proportional font, no gutters, centred column. */
const LIVE_PREVIEW_THEME = EditorView.theme({
  '.cm-scroller': {
    fontFamily: "var(--p-font-family, 'Inter', system-ui, sans-serif)",
    fontSize: '15px',
    lineHeight: '1.7',
  },
  '.cm-content': {
    maxWidth: '820px',
    margin: '0 auto',
    padding: '24px 32px 24px 60px',
    flexGrow: '1',
  },
  '.cm-gutters': { display: 'none' },
  '.cm-activeLine': { backgroundColor: 'transparent' },
  '.cm-lp-heading, .cm-lp-heading *': { fontWeight: '700', textDecoration: 'none' },
  '.cm-lp-h1': { fontSize: '1.9em', lineHeight: '1.3', paddingTop: '0.4em' },
  '.cm-lp-h2': { fontSize: '1.5em', lineHeight: '1.35', paddingTop: '0.3em' },
  '.cm-lp-h3': { fontSize: '1.25em', paddingTop: '0.2em' },
  '.cm-lp-h4': { fontSize: '1.1em' },
  '.cm-lp-strong, .cm-lp-strong *': { fontWeight: '700' },
  '.cm-lp-em, .cm-lp-em *': { fontStyle: 'italic' },
  '.cm-lp-strike, .cm-lp-strike *': { textDecoration: 'line-through' },
  '.cm-lp-code': {
    fontFamily: MONOSPACE,
    fontSize: '0.9em',
    padding: '1px 4px',
    borderRadius: '4px',
    backgroundColor: 'color-mix(in srgb, currentColor 10%, transparent)',
  },
  '.cm-lp-link, .cm-lp-link *': {
    cursor: 'pointer',
    color: 'var(--p-primary-color, #3b82f6)',
    textDecoration: 'underline',
  },
  '.cm-lp-quote': {
    borderLeft: '3px solid color-mix(in srgb, currentColor 30%, transparent)',
    paddingLeft: '14px',
    fontStyle: 'italic',
  },
  '.cm-lp-codeblock': {
    fontFamily: MONOSPACE,
    fontSize: '0.88em',
    backgroundColor: 'color-mix(in srgb, currentColor 7%, transparent)',
    paddingLeft: '12px',
  },
  '.cm-lp-bullet': { display: 'inline-block', width: '1em', fontWeight: '700' },
  '.cm-lp-task': { margin: '0 6px 0 0', verticalAlign: 'middle', cursor: 'pointer' },
  '.cm-lp-rule': {
    display: 'inline-block',
    width: '100%',
    verticalAlign: 'middle',
    borderTop: '1px solid color-mix(in srgb, currentColor 25%, transparent)',
  },
  '.cm-lp-codeinfo': { fontSize: '0.8em', opacity: '0.6' },
  '.cm-lp-image': { maxWidth: '100%', maxHeight: '480px', borderRadius: '6px', display: 'block' },
});

/** Host callbacks of the live preview. */
export interface LivePreviewOptions {
  /** Opens a clicked link, pill or card. */
  readonly openLink: LinkOpener;
  /** Mounts the live link preview cards. */
  readonly mountCard?: LinkCardMount;
}

/**
 * Notion-like editing: Markdown is rendered in place and its syntax hidden. In-app links become
 * pills and `![…](/in-app/link)` preview cards; Alt-click (or moving the cursor in) edits a link.
 *
 * @param options - Link opener and details loader.
 * @returns Extensions.
 */
export function livePreview(options: LivePreviewOptions): Extension[] {
  return [
    livePreviewPlugin,
    atomicSyntax,
    clickableLinks(options.openLink),
    ...(options.mountCard === undefined ? [] : [linkCardMount.of(options.mountCard)]),
    Prec.high(LIVE_PREVIEW_THEME),
  ];
}
