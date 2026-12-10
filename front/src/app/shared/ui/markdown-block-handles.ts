import { startCompletion } from '@codemirror/autocomplete';
import { ensureSyntaxTree, syntaxTree } from '@codemirror/language';
import type { EditorState, Extension } from '@codemirror/state';
import { EditorView, ViewPlugin, type ViewUpdate } from '@codemirror/view';
import { type BlockKind, type MarkdownBlock, moveBlock } from '../text/markdown-blocks';

const LIST_KINDS: Readonly<Record<string, BlockKind>> = {
  BulletList: 'bullet',
  OrderedList: 'ordered',
};
const PARSE_TIMEOUT_MS = 200;
const HANDLE_HEIGHT_PX = 24;
const HANDLE_INSET_PX = 4;
const DRAG_THRESHOLD_PX = 4;
const DROP_LINE_OFFSET_PX = 2;
const GRIP = '⠿';
const NEW_BLOCK = '\n\n/';

/**
 * Block spanning the whole lines of a node.
 *
 * @param state - Editor state.
 * @param from - Node start.
 * @param to - Node end.
 * @param kind - Block kind.
 * @returns Block.
 */
function lineBlock(state: EditorState, from: number, to: number, kind: BlockKind): MarkdownBlock {
  const endLine = state.doc.lineAt(to);
  const end = endLine.from === to && to > from ? to - 1 : to;
  return { from: state.doc.lineAt(from).from, to: state.doc.lineAt(end).to, kind };
}

/**
 * Top-level blocks of the document (each item of a top-level list is its own block).
 *
 * @param state - Editor state.
 * @returns Blocks in document order.
 */
export function documentBlocks(state: EditorState): MarkdownBlock[] {
  const tree = ensureSyntaxTree(state, state.doc.length, PARSE_TIMEOUT_MS) ?? syntaxTree(state);
  const blocks: MarkdownBlock[] = [];
  for (let node = tree.topNode.firstChild; node !== null; node = node.nextSibling) {
    const kind = LIST_KINDS[node.name];
    if (kind === undefined) {
      blocks.push(lineBlock(state, node.from, node.to, 'other'));
      continue;
    }
    for (let item = node.firstChild; item !== null; item = item.nextSibling) {
      if (item.name === 'ListItem') {
        blocks.push(lineBlock(state, item.from, item.to, kind));
      }
    }
  }
  return blocks;
}

/**
 * Small button of the handle.
 *
 * @param className - CSS class.
 * @param label - Accessible label.
 * @param content - Icon class (`pi …`) or text.
 * @returns Button.
 */
function handleButton(className: string, label: string, content: string): HTMLButtonElement {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = className;
  button.title = label;
  button.setAttribute('aria-label', label);
  if (content.startsWith('pi ')) {
    const icon = document.createElement('i');
    icon.className = content;
    button.append(icon);
  } else {
    button.textContent = content;
  }
  return button;
}

/** Drag in progress. */
interface DragState {
  readonly source: number;
  readonly startY: number;
  boundary: number;
  moved: boolean;
}

/** Notion-like block handles: `+` adds a block below, the grip drags the block elsewhere. */
class BlockHandles {
  private readonly handle = document.createElement('div');
  private readonly dropLine = document.createElement('div');
  private blocks: MarkdownBlock[] = [];
  private hovered = -1;
  private drag: DragState | null = null;
  private readonly onMouseMove = (event: MouseEvent): void => {
    this.hover(event.clientY);
  };
  private readonly onMouseLeave = (event: MouseEvent): void => {
    if (this.drag === null && !this.handle.contains(event.relatedTarget as Node | null)) {
      this.hide();
    }
  };

  /**
   * @param view - Editor.
   */
  constructor(private readonly view: EditorView) {
    this.handle.className = 'cm-block-handle';
    this.dropLine.className = 'cm-block-drop';
    const add = handleButton('cm-block-add', 'Add a block below', 'pi pi-plus');
    const grip = handleButton('cm-block-grip', 'Drag to move, click to select', GRIP);
    this.handle.append(add, grip);
    this.hide();
    view.scrollDOM.append(this.handle, this.dropLine);
    view.scrollDOM.addEventListener('mousemove', this.onMouseMove);
    view.scrollDOM.addEventListener('mouseleave', this.onMouseLeave);
    add.addEventListener('mousedown', (event) => {
      event.preventDefault();
    });
    add.addEventListener('click', () => {
      this.addBelow();
    });
    grip.addEventListener('pointerdown', (event) => {
      this.startDrag(event, grip);
    });
    grip.addEventListener('pointermove', (event) => {
      this.dragTo(event.clientY);
    });
    grip.addEventListener('pointerup', () => {
      this.endDrag();
    });
  }

  /**
   * Hide the handle while typing.
   *
   * @param update - View update.
   */
  update(update: ViewUpdate): void {
    if (update.docChanged && this.drag === null) {
      this.hide();
    }
  }

  /** Remove the handle and its listeners. */
  destroy(): void {
    this.view.scrollDOM.removeEventListener('mousemove', this.onMouseMove);
    this.view.scrollDOM.removeEventListener('mouseleave', this.onMouseLeave);
    this.handle.remove();
    this.dropLine.remove();
  }

  /**
   * Vertical offset turning document coordinates into scroller coordinates.
   *
   * @returns Pixels.
   */
  private scrollerOffset(): number {
    const scroller = this.view.scrollDOM;
    return this.view.documentTop - scroller.getBoundingClientRect().top + scroller.scrollTop;
  }

  /**
   * Left edge of the text column in scroller coordinates.
   *
   * @returns Pixels.
   */
  private contentLeft(): number {
    const scroller = this.view.scrollDOM;
    const content = this.view.contentDOM.getBoundingClientRect();
    return content.left - scroller.getBoundingClientRect().left + scroller.scrollLeft;
  }

  /**
   * Vertical extent of a block in document coordinates.
   *
   * @param block - Block.
   * @returns Top and bottom.
   */
  private extent(block: MarkdownBlock): { top: number; bottom: number } {
    return {
      top: this.view.lineBlockAt(block.from).top,
      bottom: this.view.lineBlockAt(block.to).bottom,
    };
  }

  /**
   * Show the handle next to the block under the pointer.
   *
   * @param clientY - Pointer position.
   */
  private hover(clientY: number): void {
    if (this.drag !== null) {
      return;
    }
    const y = clientY - this.view.documentTop;
    this.blocks = documentBlocks(this.view.state);
    this.hovered = this.blocks.findIndex((block) => {
      const { top, bottom } = this.extent(block);
      return y >= top && y < bottom;
    });
    const block = this.blocks[this.hovered];
    if (block === undefined) {
      this.hide();
      return;
    }
    const firstLine = this.view.lineBlockAt(block.from);
    const top = firstLine.top + Math.max(0, (firstLine.height - HANDLE_HEIGHT_PX) / 2);
    this.handle.style.top = `${String(top + this.scrollerOffset())}px`;
    this.handle.style.left = `${String(this.contentLeft() + HANDLE_INSET_PX)}px`;
    this.handle.style.display = 'flex';
  }

  /** Hide the handle and the drop line. */
  private hide(): void {
    this.handle.style.display = 'none';
    this.dropLine.style.display = 'none';
  }

  /** Add an empty block below the hovered one and open the `/` menu. */
  private addBelow(): void {
    const block = this.blocks[this.hovered];
    if (block === undefined) {
      return;
    }
    const cursor = block.to + NEW_BLOCK.length;
    this.view.dispatch({
      changes: { from: block.to, insert: NEW_BLOCK },
      selection: { anchor: cursor },
      scrollIntoView: true,
    });
    this.view.focus();
    startCompletion(this.view);
  }

  /**
   * Start dragging the hovered block.
   *
   * @param event - Pointer event.
   * @param grip - Grip button (captures the pointer).
   */
  private startDrag(event: PointerEvent, grip: HTMLElement): void {
    if (this.hovered < 0) {
      return;
    }
    event.preventDefault();
    grip.setPointerCapture(event.pointerId);
    this.drag = {
      source: this.hovered,
      startY: event.clientY,
      boundary: this.hovered,
      moved: false,
    };
  }

  /**
   * Follow the pointer: pick the nearest boundary between blocks and show the drop line there.
   *
   * @param clientY - Pointer position.
   */
  private dragTo(clientY: number): void {
    const drag = this.drag;
    if (drag === null) {
      return;
    }
    drag.moved ||= Math.abs(clientY - drag.startY) > DRAG_THRESHOLD_PX;
    if (!drag.moved) {
      return;
    }
    const y = clientY - this.view.documentTop;
    const extents = this.blocks.map((block) => this.extent(block));
    const boundary = extents.findIndex(({ top, bottom }) => y < (top + bottom) / 2);
    drag.boundary = boundary === -1 ? this.blocks.length : boundary;
    const lineY =
      extents[drag.boundary]?.top ?? (extents.at(-1)?.bottom ?? 0) + DROP_LINE_OFFSET_PX;
    this.dropLine.style.top = `${String(lineY + this.scrollerOffset() - DROP_LINE_OFFSET_PX)}px`;
    this.dropLine.style.left = `${String(this.contentLeft())}px`;
    this.dropLine.style.width = `${String(this.view.contentDOM.clientWidth)}px`;
    this.dropLine.style.display = 'block';
  }

  /** Drop the block (or select it after a plain click). */
  private endDrag(): void {
    const drag = this.drag;
    this.drag = null;
    this.dropLine.style.display = 'none';
    const block = this.blocks[drag?.source ?? -1];
    if (drag === null || block === undefined) {
      return;
    }
    if (!drag.moved) {
      this.view.dispatch({ selection: { anchor: block.from, head: block.to } });
      this.view.focus();
      return;
    }
    const doc = this.view.state.doc.toString();
    const move = moveBlock(doc, this.blocks, drag.source, drag.boundary);
    if (move !== null) {
      this.view.dispatch({
        changes: { from: move.from, to: move.to, insert: move.insert },
        selection: { anchor: move.movedFrom },
      });
      this.view.focus();
    }
    this.hide();
  }
}

/** Handle and drop line styling. */
const BLOCK_HANDLES_THEME = EditorView.theme({
  '.cm-block-handle': {
    position: 'absolute',
    zIndex: '5',
    gap: '1px',
    height: `${String(HANDLE_HEIGHT_PX)}px`,
    alignItems: 'center',
  },
  '.cm-block-handle button': {
    display: 'inline-flex',
    alignItems: 'center',
    justifyContent: 'center',
    width: '22px',
    height: `${String(HANDLE_HEIGHT_PX)}px`,
    padding: '0',
    border: 'none',
    borderRadius: '4px',
    background: 'transparent',
    color: 'inherit',
    opacity: '0.45',
    fontSize: '14px',
    cursor: 'pointer',
  },
  '.cm-block-handle button:hover': {
    opacity: '1',
    backgroundColor: 'color-mix(in srgb, currentColor 10%, transparent)',
  },
  '.cm-block-handle .pi': { fontSize: '12px' },
  '.cm-block-grip': { cursor: 'grab', touchAction: 'none' },
  '.cm-block-drop': {
    position: 'absolute',
    zIndex: '5',
    height: '3px',
    borderRadius: '2px',
    backgroundColor: 'var(--p-primary-color, #3b82f6)',
    pointerEvents: 'none',
  },
});

/**
 * Notion-like block handles (add below, drag to move, click to select).
 *
 * @returns Extensions.
 */
export function blockHandles(): Extension[] {
  return [ViewPlugin.fromClass(BlockHandles), BLOCK_HANDLES_THEME];
}
