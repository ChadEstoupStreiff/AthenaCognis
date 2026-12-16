import { markdown, markdownLanguage } from '@codemirror/lang-markdown';
import { ensureSyntaxTree } from '@codemirror/language';
import { EditorState } from '@codemirror/state';
import { EditorView } from '@codemirror/view';
import { linkUrlAt, livePreview } from './markdown-live-preview';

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
      extensions: [
        markdown({ base: markdownLanguage }),
        livePreview({ openLink: () => undefined }),
      ],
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

  it('finds the URL of a clicked link unless the cursor is editing it', () => {
    const link = DOC.indexOf('[site]') + 2;
    expect(linkUrlAt(build(0).state, link)).toBe('https://example.com');
    expect(linkUrlAt(build(link).state, link)).toBeNull();
    expect(linkUrlAt(build(0).state, DOC.indexOf('bold'))).toBeNull();
  });

  it('opens a link on click', () => {
    const opened: string[] = [];
    const state = EditorState.create({
      doc: DOC,
      extensions: [
        markdown({ base: markdownLanguage }),
        livePreview({ openLink: (href) => opened.push(href) }),
      ],
    });
    ensureSyntaxTree(state, state.doc.length, PARSE_TIMEOUT_MS);
    const view = new EditorView({ state, parent: document.body });
    const link = view.contentDOM.querySelector('.cm-lp-link');
    link?.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, button: 0 }));
    expect(opened).toEqual(['https://example.com']);
    view.destroy();
  });

  it('mounts a link preview card in place of an in-app embed', () => {
    vi.stubGlobal(
      'ResizeObserver',
      class {
        observe(): undefined {
          return undefined;
        }
        disconnect(): undefined {
          return undefined;
        }
      },
    );
    const mounted: string[] = [];
    const state = EditorState.create({
      doc: 'before\n\n![Buy milk](/work?task=42)\n\nafter',
      extensions: [
        markdown({ base: markdownLanguage }),
        livePreview({
          openLink: () => undefined,
          mountCard: (_host, href, title) => {
            mounted.push(`${href} ${title}`);
            return () => undefined;
          },
        }),
      ],
    });
    ensureSyntaxTree(state, state.doc.length, PARSE_TIMEOUT_MS);
    const view = new EditorView({ state, parent: document.body });
    expect(view.contentDOM.querySelector('.ac-link-card')).not.toBeNull();
    expect(mounted).toEqual(['/work?task=42 Buy milk']);
    view.destroy();
    vi.unstubAllGlobals();
  });

  it('renders an in-app link as a pill unless the cursor is in it', () => {
    const doc = 'see [Buy milk](/work?task=42) now';
    const state = EditorState.create({
      doc,
      extensions: [
        markdown({ base: markdownLanguage }),
        livePreview({ openLink: () => undefined }),
      ],
    });
    ensureSyntaxTree(state, state.doc.length, PARSE_TIMEOUT_MS);
    const view = new EditorView({ state, parent: document.body });
    expect(view.contentDOM.querySelector('.ac-link-pill')?.textContent).toBe('Buy milkTask');
    view.dispatch({ selection: { anchor: doc.indexOf('Buy') + 1 } });
    expect(view.contentDOM.querySelector('.ac-link-pill')).toBeNull();
    view.destroy();
  });

  it('mounts a card for an embedded library file, not its preview image', () => {
    vi.stubGlobal(
      'ResizeObserver',
      class {
        observe(): undefined {
          return undefined;
        }
        disconnect(): undefined {
          return undefined;
        }
      },
    );
    const mounted: string[] = [];
    const state = EditorState.create({
      doc: 'x\n\n![Report](/f/2026-11-24/uploads/r.pdf)\n',
      extensions: [
        markdown({ base: markdownLanguage }),
        livePreview({
          openLink: () => undefined,
          mountCard: (_host, href) => {
            mounted.push(href);
            return () => undefined;
          },
        }),
      ],
    });
    ensureSyntaxTree(state, state.doc.length, PARSE_TIMEOUT_MS);
    const view = new EditorView({ state, parent: document.body });
    expect(mounted).toEqual(['/f/2026-11-24/uploads/r.pdf']);
    expect(view.contentDOM.querySelector('.cm-lp-image')).toBeNull();
    view.destroy();
    vi.unstubAllGlobals();
  });
});
