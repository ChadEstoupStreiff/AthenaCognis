import { markdown, markdownLanguage } from '@codemirror/lang-markdown';
import { ensureSyntaxTree } from '@codemirror/language';
import { EditorState } from '@codemirror/state';
import { EditorView } from '@codemirror/view';
import { livePreview } from './markdown-live-preview';

const DOC = '# Title\n\n**bold** and [site](https://example.com)\n\n- [ ] task\n- item\n\nend';
const PARSE_TIMEOUT_MS = 1000;

describe('livePreview', () => {
  /**
   * Create an editor with the live preview and the cursor at the given position.
   *
   * @param cursor - Cursor offset.
   * @returns Editor.
   */
  function build(cursor: number): EditorView {
    const state = EditorState.create({
      doc: DOC,
      selection: { anchor: cursor },
      extensions: [markdown({ base: markdownLanguage }), livePreview()],
    });
    ensureSyntaxTree(state, state.doc.length, PARSE_TIMEOUT_MS);
    const view = new EditorView({ state, parent: document.body });
    view.dispatch({ selection: { anchor: cursor } });
    return view;
  }

  /**
   * Text shown on a line.
   *
   * @param view - Editor.
   * @param line - 0-based visual line.
   * @returns Text content.
   */
  function shown(view: EditorView, line: number): string {
    return view.contentDOM.querySelectorAll('.cm-line')[line]?.textContent ?? '';
  }

  it('renders syntax', () => {
    const view = build(DOC.length);
    expect(shown(view, 0)).toBe('Title');
    expect(view.contentDOM.querySelector('.cm-lp-h1')).not.toBeNull();
    expect(shown(view, 2)).toBe('bold and site');
    expect(view.contentDOM.querySelector('input.cm-lp-task')).not.toBeNull();
    expect(view.contentDOM.querySelector('.cm-lp-bullet')).not.toBeNull();
    view.destroy();
  });

  it('hides syntax on the line being edited too', () => {
    const view = build(DOC.indexOf('bold') + 1);
    expect(shown(view, 0)).toBe('Title');
    expect(shown(view, 2)).toBe('bold and site');
    expect(view.state.doc.toString()).toBe(DOC);
    view.destroy();
  });

  it('shows a link syntax while the cursor is inside it', () => {
    const view = build(DOC.indexOf('site') + 1);
    expect(shown(view, 2)).toBe('bold and [site](https://example.com)');
    view.destroy();
  });

  it('toggles a task from its checkbox', () => {
    const view = build(DOC.length);
    const box = view.contentDOM.querySelector('input.cm-lp-task');
    box?.dispatchEvent(new MouseEvent('mousedown', { bubbles: true }));
    expect(view.state.doc.toString()).toContain('- [x] task');
    view.destroy();
  });
});
