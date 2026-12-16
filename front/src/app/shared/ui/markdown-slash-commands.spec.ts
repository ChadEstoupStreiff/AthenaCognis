import { CompletionContext, type CompletionResult } from '@codemirror/autocomplete';
import { EditorState } from '@codemirror/state';
import type { MarkdownEditorComponent } from './markdown-editor.component';
import { BASE_SLASH_COMMANDS, slashCompletionSource } from './markdown-slash-commands';

/**
 * Run the `/` menu source with the cursor at the end of a text.
 *
 * @param text - Document.
 * @returns Completion result.
 */
async function complete(text: string): Promise<CompletionResult | null> {
  const state = EditorState.create({ doc: text });
  const source = slashCompletionSource(BASE_SLASH_COMMANDS, () => ({}) as MarkdownEditorComponent);
  return source(new CompletionContext(state, text.length, false));
}

describe('slashCompletionSource', () => {
  it('opens at the start of a line and after a space', async () => {
    expect((await complete('/'))?.from).toBe(0);
    expect((await complete('word /hea'))?.from).toBe(5);
  });

  it('stays closed inside words and paths', async () => {
    expect(await complete('and/or')).toBeNull();
  });

  it('lists every built-in block', async () => {
    const labels = (await complete('/'))?.options.map((option) => option.displayLabel);
    expect(labels).toContain('Heading 1');
    expect(labels).toContain('To-do list');
    expect(labels).toContain('Table');
    expect(labels).toContain('URL');
  });

  it('groups entries in ordered sections with descriptions', async () => {
    const options = (await complete('/'))?.options ?? [];
    const heading = options.find((option) => option.displayLabel === 'Heading 1');
    const table = options.find((option) => option.displayLabel === 'Table');
    expect(heading?.section).toEqual({ name: 'Basic blocks', rank: 0 });
    expect(table?.section).toEqual({ name: 'Insert', rank: 1 });
    expect(heading).toHaveProperty('description', 'Big section heading');
  });
});
