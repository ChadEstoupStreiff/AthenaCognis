import {
  autocompletion,
  type Completion,
  type CompletionResult,
  type CompletionSection,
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
  /** Menu section title (defaults to `More`). */
  readonly section?: string;
  readonly run: (editor: MarkdownEditorComponent) => void;
}

/** Completion carrying its menu icon. */
interface SlashCompletion extends Completion {
  readonly icon: string;
  readonly description: string;
}

const SLASH_TRIGGER = /(?:^|\s)\/[\w-]*$/;
const SLASH_VALID = /^\/[\w-]*$/;
const SLASH_TYPE = 'slash';
const ICON_POSITION = 20;
const DESCRIPTION_POSITION = 60;
const BASIC_SECTION = 'Basic blocks';
const INSERT_SECTION = 'Insert';
const DEFAULT_SECTION = 'More';
const MENU_MAX_HEIGHT = '22em';
/** Section display order (unknown sections go last, by name). */
const SECTION_ORDER = [BASIC_SECTION, INSERT_SECTION, 'Post-it', DEFAULT_SECTION];

/**
 * Ranked menu section of a title.
 *
 * @param name - Section title.
 * @returns Section with its display rank.
 */
function menuSection(name: string): CompletionSection {
  const index = SECTION_ORDER.indexOf(name);
  return { name, rank: index === -1 ? SECTION_ORDER.length : index };
}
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
    section: BASIC_SECTION,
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
    section: INSERT_SECTION,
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
    section: INSERT_SECTION,
    run: (editor: MarkdownEditorComponent): void => {
      editor.block(CODE_BLOCK, CODE_CLOSE_LENGTH);
    },
  },
  {
    label: 'URL',
    icon: 'pi pi-globe',
    hint: '⌘K',
    description: 'Link to a web address',
    section: INSERT_SECTION,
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
    description: command.description,
    section: menuSection(command.section ?? DEFAULT_SECTION),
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

/**
 * Description line of a `/` menu entry.
 *
 * @param completion - Completion.
 * @returns Description element, or `null` for other completions.
 */
function renderDescription(completion: Completion): Node | null {
  if (!('description' in completion) || typeof completion.description !== 'string') {
    return null;
  }
  const description = document.createElement('span');
  description.className = 'cm-slash-description';
  description.textContent = completion.description;
  return description;
}

const SLASH_OPTION = '.cm-tooltip-autocomplete ul li[role=option]:has(.cm-slash-icon)';

/** Menu styling: icon tile, label over description, hint on the right, section headers. */
const SLASH_THEME = EditorView.theme({
  '.cm-tooltip.cm-tooltip-autocomplete': {
    border: '1px solid var(--ac-panel-border)',
    borderRadius: '10px',
    background: 'var(--p-content-background)',
    boxShadow: '0 8px 24px rgb(0 0 0 / 14%)',
    padding: '4px',
    overflow: 'hidden',
  },
  '.cm-tooltip.cm-tooltip-autocomplete > ul': {
    maxHeight: MENU_MAX_HEIGHT,
    minWidth: '300px',
    fontFamily: 'inherit',
  },
  '.cm-tooltip.cm-tooltip-autocomplete > ul > completion-section': {
    padding: '8px 8px 4px',
    border: 'none',
    fontSize: '11px',
    fontWeight: '600',
    textTransform: 'uppercase',
    letterSpacing: '0.04em',
    color: 'var(--p-text-muted-color)',
    opacity: '1',
  },
  [SLASH_OPTION]: {
    display: 'grid',
    gridTemplateColumns: '32px minmax(0, 1fr) auto',
    gridTemplateRows: 'auto auto',
    columnGap: '10px',
    alignItems: 'center',
    padding: '5px 8px',
    borderRadius: '6px',
    lineHeight: '1.3',
  },
  [`${SLASH_OPTION}[aria-selected]`]: {
    background: 'var(--p-content-hover-background)',
    color: 'var(--p-text-color)',
  },
  '.cm-completionIcon-slash': { display: 'none' },
  '.cm-slash-icon': {
    gridRow: '1 / span 2',
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'center',
    width: '32px',
    height: '32px',
    border: '1px solid var(--ac-panel-border)',
    borderRadius: '6px',
    background: 'var(--p-content-background)',
    fontSize: '14px',
  },
  [`${SLASH_OPTION} .cm-completionLabel`]: { gridColumn: '2', fontWeight: '500' },
  [`${SLASH_OPTION} .cm-completionDetail`]: {
    gridColumn: '3',
    gridRow: '1 / span 2',
    margin: '0',
    fontStyle: 'normal',
    fontFamily: 'monospace',
    fontSize: '11px',
    color: 'var(--p-text-muted-color)',
  },
  '.cm-slash-description': {
    gridColumn: '2',
    fontSize: '12px',
    color: 'var(--p-text-muted-color)',
    overflow: 'hidden',
    textOverflow: 'ellipsis',
    whiteSpace: 'nowrap',
  },
  [`${SLASH_OPTION}[aria-selected] .cm-completionMatchedText`]: { textDecoration: 'none' },
  '.cm-completionMatchedText': { textDecoration: 'none', color: 'var(--p-primary-color)' },
});

/**
 * Icons of the `/` menu.
 *
 * @returns Extensions.
 */
export function slashMenu(): Extension[] {
  return [
    autocompletion({
      addToOptions: [
        { render: renderIcon, position: ICON_POSITION },
        { render: renderDescription, position: DESCRIPTION_POSITION },
      ],
    }),
    SLASH_THEME,
  ];
}
