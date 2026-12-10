import {
  autocompletion,
  type Completion,
  type CompletionResult,
  type CompletionSource,
  pickedCompletion,
} from '@codemirror/autocomplete';
import type { Extension } from '@codemirror/state';
import { EditorView } from '@codemirror/view';
import { buildTable } from '../text/markdown-format';
import type { MarkdownEditorComponent } from './markdown-editor.component';
import { calloutBlock, INSERT_BLOCKS } from './markdown-toolbar.tools';

/** Entry of the `/` menu. */
export interface SlashCommand {
  readonly label: string;
  /** PrimeIcons class. */
  readonly icon: string;
  /** Short hint shown on the right (Markdown shortcut, …). */
  readonly hint?: string;
  /** What it does (Markdown cheatsheet). */
  readonly description: string;
  readonly run: (editor: MarkdownEditorComponent) => void;
}

/** Completion carrying its menu icon. */
interface SlashCompletion extends Completion {
  readonly icon: string;
}

const SLASH_TRIGGER = /(?:^|\s)\/[\w-]*$/;
const SLASH_VALID = /^\/[\w-]*$/;
const SLASH_TYPE = 'slash';
const ICON_POSITION = 20;
const CODE_BLOCK = '```\n\n```';
const CODE_CLOSE_LENGTH = '\n```'.length;
const TABLE_ROWS = 2;
const TABLE_COLUMNS = 3;

/**
 * Command giving the current line a block prefix.
 *
 * @param label - Label.
 * @param icon - Icon.
 * @param prefix - Line prefix.
 * @param description - What it does.
 * @returns Command.
 */
function lineCommand(
  label: string,
  icon: string,
  prefix: string,
  description: string,
): SlashCommand {
  return {
    label,
    icon,
    description,
    hint: prefix.trim(),
    run: (editor) => {
      editor.linePrefix(prefix);
    },
  };
}

/**
 * Command inserting a block.
 *
 * @param label - Label.
 * @param icon - Icon.
 * @param block - Block text.
 * @param description - What it does.
 * @returns Command.
 */
function blockCommand(
  label: string,
  icon: string,
  block: string,
  description: string,
): SlashCommand {
  return {
    label,
    icon,
    description,
    run: (editor) => {
      editor.block(block);
    },
  };
}

/** Commands every editor offers. */
export const BASE_SLASH_COMMANDS: readonly SlashCommand[] = [
  lineCommand('Text', 'pi pi-align-left', '', 'Turn the line into plain text'),
  lineCommand('Heading 1', 'pi pi-heading', '# ', 'Big section heading'),
  lineCommand('Heading 2', 'pi pi-heading', '## ', 'Medium section heading'),
  lineCommand('Heading 3', 'pi pi-heading', '### ', 'Small section heading'),
  lineCommand('Bulleted list', 'pi pi-list', '- ', 'Simple bulleted list'),
  lineCommand('Numbered list', 'pi pi-sort-numeric-down', '1. ', 'List with numbers'),
  lineCommand('To-do list', 'pi pi-check-square', '- [ ] ', 'Tasks to tick off'),
  lineCommand('Quote', 'pi pi-comment', '> ', 'Quoted text'),
  {
    label: 'Code',
    icon: 'pi pi-code',
    hint: '```',
    description: 'Code block',
    run: (editor: MarkdownEditorComponent): void => {
      editor.block(CODE_BLOCK, CODE_CLOSE_LENGTH);
    },
  },
  {
    label: 'URL',
    icon: 'pi pi-globe',
    hint: '⌘K',
    description: 'Link to a web address',
    run: (editor: MarkdownEditorComponent): void => {
      editor.link();
    },
  },
  blockCommand('Divider', 'pi pi-minus', '---', 'Horizontal line'),
  blockCommand(
    'Table',
    'pi pi-table',
    buildTable(TABLE_ROWS, TABLE_COLUMNS),
    'Table with a header row',
  ),
  blockCommand('Callout', 'pi pi-info-circle', calloutBlock('Note'), 'Highlighted note box'),
  ...INSERT_BLOCKS.map((insert) =>
    blockCommand(insert.label, insert.icon, insert.block, insert.description),
  ),
];

/**
 * Menu entry of a command.
 *
 * @param command - Command.
 * @param editor - Editor running it.
 * @returns Completion.
 */
function toCompletion(
  command: SlashCommand,
  editor: () => MarkdownEditorComponent,
): SlashCompletion {
  return {
    label: `/${command.label}`,
    displayLabel: command.label,
    detail: command.hint,
    type: SLASH_TYPE,
    icon: command.icon,
    apply: (view, completion, from, to) => {
      view.dispatch({ changes: { from, to }, annotations: pickedCompletion.of(completion) });
      command.run(editor());
    },
  };
}

/**
 * `/` menu at the start of a line or after a space.
 *
 * @param commands - Commands.
 * @param editor - Editor running them.
 * @returns Completion source.
 */
export function slashCompletionSource(
  commands: readonly SlashCommand[],
  editor: () => MarkdownEditorComponent,
): CompletionSource {
  return (context): CompletionResult | null => {
    const match = context.matchBefore(SLASH_TRIGGER);
    if (match === null) {
      return null;
    }
    const from = match.from + (match.text.startsWith('/') ? 0 : 1);
    return {
      from,
      options: commands.map((command) => toCompletion(command, editor)),
      filter: true,
      validFor: SLASH_VALID,
    };
  };
}

/**
 * PrimeIcons icon of a `/` menu entry.
 *
 * @param completion - Completion.
 * @returns Icon element, or `null` for other completions.
 */
function renderIcon(completion: Completion): Node | null {
  if (!('icon' in completion) || typeof completion.icon !== 'string') {
    return null;
  }
  const icon = document.createElement('i');
  icon.className = `${completion.icon} cm-slash-icon`;
  icon.setAttribute('aria-hidden', 'true');
  return icon;
}

/** Menu styling: PrimeIcons instead of CodeMirror's type icons. */
const SLASH_THEME = EditorView.theme({
  '.cm-completionIcon-slash': { display: 'none' },
  '.cm-slash-icon': { width: '1.4em', fontSize: '12px', opacity: '0.7' },
  '.cm-tooltip-autocomplete ul li[role=option]': { padding: '3px 8px 3px 6px' },
});

/**
 * Icons of the `/` menu.
 *
 * @returns Extensions.
 */
export function slashMenu(): Extension[] {
  return [
    autocompletion({ addToOptions: [{ render: renderIcon, position: ICON_POSITION }] }),
    SLASH_THEME,
  ];
}
