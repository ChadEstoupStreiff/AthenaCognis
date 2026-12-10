/** Kind of a top-level block: items of the same list kind stay on consecutive lines. */
export type BlockKind = 'bullet' | 'ordered' | 'other';

/** Top-level block of a Markdown document, spanning whole lines. */
export interface MarkdownBlock {
  /** Start of its first line. */
  readonly from: number;
  /** End of its last line. */
  readonly to: number;
  readonly kind: BlockKind;
}

/** Replacement moving a block, with where the moved block now starts. */
export interface BlockMove {
  readonly from: number;
  readonly to: number;
  readonly insert: string;
  readonly movedFrom: number;
}

const TIGHT_SEPARATOR = '\n';
const BLOCK_SEPARATOR = '\n\n';

/**
 * Text between two consecutive blocks.
 *
 * @param previous - Upper block.
 * @param next - Lower block.
 * @returns One newline between items of the same list, a blank line otherwise.
 */
function separator(previous: MarkdownBlock, next: MarkdownBlock): string {
  return previous.kind !== 'other' && previous.kind === next.kind
    ? TIGHT_SEPARATOR
    : BLOCK_SEPARATOR;
}

/**
 * Block order after moving one block to a boundary.
 *
 * @param count - Number of blocks.
 * @param source - Index of the moved block.
 * @param boundary - Drop boundary (0 = before the first block, `count` = after the last).
 * @returns Block indexes in their new order.
 */
function reorder(count: number, source: number, boundary: number): number[] {
  const order = Array.from({ length: count }, (_, index) => index);
  order.splice(source, 1);
  order.splice(boundary > source ? boundary - 1 : boundary, 0, source);
  return order;
}

/**
 * Whether dropping a block at a boundary moves it.
 *
 * @param count - Number of blocks.
 * @param source - Index of the moved block.
 * @param boundary - Drop boundary.
 * @returns `false` when out of range or next to the block itself.
 */
function isMove(count: number, source: number, boundary: number): boolean {
  const isValid = source >= 0 && source < count && boundary >= 0 && boundary <= count;
  return isValid && boundary !== source && boundary !== source + 1;
}

/**
 * Move a block to a boundary between blocks (Notion-style drag and drop).
 *
 * Only the text from the first to the last affected block is rewritten; separators there are
 * normalised (blank line between blocks, single newline between items of the same list).
 *
 * @param doc - Document.
 * @param blocks - Top-level blocks, in document order.
 * @param source - Index of the moved block.
 * @param boundary - Drop boundary (0 = before the first block, `blocks.length` = after the last).
 * @returns Replacement, or `null` when the block would not move.
 */
export function moveBlock(
  doc: string,
  blocks: readonly MarkdownBlock[],
  source: number,
  boundary: number,
): BlockMove | null {
  if (!isMove(blocks.length, source, boundary)) {
    return null;
  }
  const target = boundary > source ? boundary - 1 : boundary;
  const low = Math.min(source, target);
  const high = Math.max(source, target);
  const affected = reorder(blocks.length, source, boundary)
    .slice(low, high + 1)
    .flatMap((index) => blocks[index] ?? []);
  const first = blocks[low];
  const last = blocks[high];
  const moved = blocks[source];
  if (first === undefined || last === undefined || moved === undefined) {
    return null;
  }
  let insert = '';
  let movedFrom = first.from;
  affected.forEach((block, index) => {
    const previous = affected[index - 1];
    insert += previous === undefined ? '' : separator(previous, block);
    if (block === moved) {
      movedFrom = first.from + insert.length;
    }
    insert += doc.slice(block.from, block.to);
  });
  return { from: first.from, to: last.to, insert, movedFrom };
}
