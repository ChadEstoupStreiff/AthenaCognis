import { markdown, markdownLanguage } from '@codemirror/lang-markdown';
import { EditorState } from '@codemirror/state';
import { documentBlocks } from './markdown-block-handles';

describe('documentBlocks', () => {
  it('splits top-level lists into items and spans whole lines', () => {
    const doc = '# Title\n\nPara\nnext\n\n- a\n  - nested\n- b\n\n1. one\n\n```\ncode\n```';
    const state = EditorState.create({ doc, extensions: [markdown({ base: markdownLanguage })] });
    const blocks = documentBlocks(state).map((block) => [
      doc.slice(block.from, block.to),
      block.kind,
    ]);
    expect(blocks).toEqual([
      ['# Title', 'other'],
      ['Para\nnext', 'other'],
      ['- a\n  - nested', 'bullet'],
      ['- b', 'bullet'],
      ['1. one', 'ordered'],
      ['```\ncode\n```', 'other'],
    ]);
  });
});
