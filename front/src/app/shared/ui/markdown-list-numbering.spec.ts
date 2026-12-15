import { describe, expect, it } from 'vitest';
import { markdown, markdownLanguage } from '@codemirror/lang-markdown';
import { EditorState, Transaction } from '@codemirror/state';
import { listRenumbering } from './markdown-list-numbering';

/**
 * Editor state with list renumbering on.
 *
 * @param doc - Document.
 * @returns State.
 */
function create(doc: string): EditorState {
  return EditorState.create({
    doc,
    extensions: [markdown({ base: markdownLanguage }), listRenumbering()],
  });
}

/**
 * Document after deleting a piece of text.
 *
 * @param doc - Document.
 * @param piece - Text to delete (first occurrence).
 * @param remote - Whether the change is an outside sync.
 * @returns New document.
 */
function deleteText(doc: string, piece: string, remote = false): string {
  const from = doc.indexOf(piece);
  const state = create(doc);
  return state
    .update({
      changes: { from, to: from + piece.length },
      annotations: remote ? Transaction.remote.of(true) : [],
    })
    .state.doc.toString();
}

describe('listRenumbering', () => {
  it('renumbers a tight list after deleting an item', () => {
    expect(deleteText('1. a\n2. b\n3. c\n4. d', '2. b\n')).toBe('1. a\n2. c\n3. d');
  });

  it('renumbers a loose list with paragraphs and blank lines between items', () => {
    const doc = '**Q**\n1. a\n\n2. b\n\n3. c\ntext\n\n4. d\n\n5. e\n';
    expect(deleteText(deleteText(doc, '4. d\n\n'), '2. b\n\n')).toBe(
      '**Q**\n1. a\n\n2. c\ntext\n\n3. e\n',
    );
  });

  it('keeps the start number and the delimiter', () => {
    expect(deleteText('3) a\n4) b\n5) c', '4) b\n')).toBe('3) a\n4) c');
  });

  it('renumbers nested lists on their own', () => {
    expect(deleteText('1. a\n   1. x\n   2. y\n   3. z\n2. b', '   2. y\n')).toBe(
      '1. a\n   1. x\n   2. z\n2. b',
    );
  });

  it('leaves outside syncs and untouched lists alone', () => {
    expect(deleteText('1. a\n3. c\n\npara\n\nend', 'end', true)).toBe('1. a\n3. c\n\npara\n\n');
    expect(deleteText('1. a\n3. c\n\npara\n\nend', 'end')).toBe('1. a\n3. c\n\npara\n\n');
  });
});
