import { describe, expect, it } from 'vitest';
import { type BlockKind, type MarkdownBlock, moveBlock } from './markdown-blocks';

/**
 * Blocks of a document whose blocks are given as text pieces.
 *
 * @param pieces - Block texts with their kind and the separator following them.
 * @returns Document and its blocks.
 */
function build(pieces: readonly [string, BlockKind, string][]): {
  doc: string;
  blocks: MarkdownBlock[];
} {
  let doc = '';
  const blocks: MarkdownBlock[] = [];
  for (const [text, kind, after] of pieces) {
    blocks.push({ from: doc.length, to: doc.length + text.length, kind });
    doc += text + after;
  }
  return { doc, blocks };
}

/**
 * Apply a block move.
 *
 * @param doc - Document.
 * @param blocks - Blocks.
 * @param source - Moved block.
 * @param boundary - Drop boundary.
 * @returns New document.
 */
function apply(doc: string, blocks: MarkdownBlock[], source: number, boundary: number): string {
  const move = moveBlock(doc, blocks, source, boundary);
  return move === null ? doc : doc.slice(0, move.from) + move.insert + doc.slice(move.to);
}

describe('moveBlock', () => {
  const { doc, blocks } = build([
    ['# Title', 'other', '\n\n'],
    ['Para', 'other', '\n\n'],
    ['- a', 'bullet', '\n'],
    ['- b', 'bullet', '\n\n'],
    ['End', 'other', '\n'],
  ]);

  it('moves a block down, keeping blank lines between blocks', () => {
    expect(apply(doc, blocks, 0, 2)).toBe('Para\n\n# Title\n\n- a\n- b\n\nEnd\n');
  });

  it('moves a block up', () => {
    expect(apply(doc, blocks, 4, 0)).toBe('End\n\n# Title\n\nPara\n\n- a\n- b\n');
  });

  it('reorders list items without blank lines', () => {
    expect(apply(doc, blocks, 3, 2)).toBe('# Title\n\nPara\n\n- b\n- a\n\nEnd\n');
  });

  it('moves a list item out of its list', () => {
    expect(apply(doc, blocks, 2, 5)).toBe('# Title\n\nPara\n\n- b\n\nEnd\n\n- a\n');
  });

  it('reports where the moved block starts', () => {
    const move = moveBlock(doc, blocks, 0, 2);
    expect(move?.insert.slice(move.movedFrom - move.from)).toMatch(/^# Title/);
  });

  it('ignores drops next to the block itself', () => {
    expect(moveBlock(doc, blocks, 1, 1)).toBeNull();
    expect(moveBlock(doc, blocks, 1, 2)).toBeNull();
  });
});
