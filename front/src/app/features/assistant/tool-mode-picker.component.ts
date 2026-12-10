import { ChangeDetectionStrategy, Component, computed, inject, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ButtonModule } from 'primeng/button';
import { IconFieldModule } from 'primeng/iconfield';
import { InputIconModule } from 'primeng/inputicon';
import { InputTextModule } from 'primeng/inputtext';
import { TooltipModule } from 'primeng/tooltip';
import type { AssistantTool } from '@domain/contracts';
import { modeLabel, TOOL_MODES, ToolChoices } from '../../core/chat/tool-choices';

/** Section of the picker. */
interface ToolGroup {
  readonly key: AssistantTool['group'];
  readonly title: string;
  readonly hint: string;
  readonly icon: string;
}

/** Sections, in display order. */
export const TOOL_GROUPS: readonly ToolGroup[] = [
  {
    key: 'files',
    title: 'Files',
    hint: 'Your library: search and read files, add them to projects.',
    icon: 'pi pi-folder-open',
  },
  {
    key: 'projects',
    title: 'Projects & tasks',
    hint: 'Projects, tasks and boards: list them, create tasks.',
    icon: 'pi pi-briefcase',
  },
  {
    key: 'time',
    title: 'Time',
    hint: 'Logged hours: search them, log new ones.',
    icon: 'pi pi-clock',
  },
  {
    key: 'people',
    title: 'Mail & people',
    hint: 'Stored mail and contacts.',
    icon: 'pi pi-envelope',
  },
  {
    key: 'notes',
    title: 'Notes',
    hint: 'Your post-its: search, read, create, add to them.',
    icon: 'pi pi-pen-to-square',
  },
  {
    key: 'meetings',
    title: 'Meetings',
    hint: 'Recorded meetings: find them, read their AI notes and transcript.',
    icon: 'pi pi-microphone',
  },
  {
    key: 'activity',
    title: 'Activity & research',
    hint: 'What you did over a period, and scholarly paper search.',
    icon: 'pi pi-chart-line',
  },
  {
    key: 'conversation',
    title: 'Conversation',
    hint: 'Items kept in the context of this conversation.',
    icon: 'pi pi-comments',
  },
  {
    key: 'internet',
    title: 'Internet',
    hint: 'Search the web and read public pages or online PDFs.',
    icon: 'pi pi-globe',
  },
  {
    key: 'code',
    title: 'Code',
    hint: 'Run Python in a sandbox for exact computation (no network, no access to your files).',
    icon: 'pi pi-code',
  },
  {
    key: 'profile',
    title: 'You',
    hint: 'Your “About me” text (Settings → Assistant).',
    icon: 'pi pi-user',
  },
];

/**
 * Whether a tool matches a search: every word appears in its name, description or section title.
 *
 * @param tool - Tool.
 * @param group - Its section.
 * @param query - Search text (case and underscores ignored).
 * @returns True when it matches (always for an empty search).
 */
export function matchesTool(tool: AssistantTool, group: ToolGroup, query: string): boolean {
  const haystack = `${tool.name} ${tool.description} ${group.title}`
    .toLowerCase()
    .replaceAll('_', ' ');
  return query
    .toLowerCase()
    .replaceAll('_', ' ')
    .split(/\s+/)
    .filter((word) => word !== '')
    .every((word) => haystack.includes(word));
}

/**
 * Picker boxes of the assistant tools, three states per box: each click cycles
 * Disabled → Ask first → Auto. Used by the composer Tools popup and by Settings.
 */
@Component({
  selector: 'ac-tool-mode-picker',
  imports: [
    FormsModule,
    ButtonModule,
    IconFieldModule,
    InputIconModule,
    InputTextModule,
    TooltipModule,
  ],
  template: `
    <p class="intro">
      Click a tool to change its mode: <span class="legend">Disabled</span> →
      <span class="legend ask">Ask first</span> (it says what it wants to do and waits for your
      approval) → <span class="legend auto">Auto</span>. Saved for every conversation.
    </p>
    <p-iconfield class="search">
      <p-inputicon class="pi pi-search" />
      <input
        pInputText
        type="search"
        placeholder="Search tools…"
        [ngModel]="query()"
        (ngModelChange)="query.set($event)"
        aria-label="Search tools"
      />
    </p-iconfield>
    @for (section of sections(); track section.group.key) {
      <div class="category">
        <h4><i [class]="section.group.icon" aria-hidden="true"></i>{{ section.group.title }}</h4>
        <span class="bulk">
          @for (option of modes; track option.value) {
            <p-button
              [label]="option.label"
              size="small"
              severity="secondary"
              [text]="true"
              (onClick)="choices.setGroupMode(section.clickable, option.value)"
            />
          }
        </span>
      </div>
      <small class="hint">{{ section.group.hint }}</small>
      <div class="boxes">
        @for (tool of section.tools; track tool.name) {
          @let mode = choices.mode(tool.name);
          @let isLocked = locked().has(tool.name);
          <div class="slot">
            <button
              type="button"
              class="box"
              [class.ask]="!isLocked && mode === 'ask'"
              [class.auto]="!isLocked && mode === 'auto'"
              [disabled]="isLocked"
              [pTooltip]="tool.description"
              tooltipPosition="top"
              [showDelay]="300"
              [attr.aria-label]="tool.name + ': ' + (isLocked ? lockedLabel() : label(mode))"
              (click)="choices.cycleTool(tool.name)"
            >
              <i [class]="section.group.icon" aria-hidden="true"></i>
              <span class="text">
                <code>{{ tool.name }}</code>
                <small>{{ tool.description }}</small>
              </span>
            </button>
            <small
              class="mode"
              [class.ask]="!isLocked && mode === 'ask'"
              [class.auto]="!isLocked && mode === 'auto'"
              aria-hidden="true"
              >{{ isLocked ? lockedLabel() : label(mode) }}</small
            >
          </div>
        }
      </div>
    } @empty {
      <p class="ac-muted none">No tool matches “{{ query() }}”.</p>
    }
  `,
  styleUrl: './tool-mode-picker.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class ToolModePickerComponent {
  protected readonly choices = inject(ToolChoices);
  /** Tools shown. */
  readonly tools = input.required<readonly AssistantTool[]>();
  /** Names shown but not clickable (not offered with the current settings). */
  readonly locked = input<ReadonlySet<string>>(new Set());
  /** Mode text of a locked box. */
  readonly lockedLabel = input('Unavailable');
  protected readonly modes = TOOL_MODES;
  protected readonly label = modeLabel;
  /** Search text; section bulk buttons apply to the matching tools only. */
  protected readonly query = signal('');
  protected readonly sections = computed(() =>
    TOOL_GROUPS.map((group) => ({
      group,
      tools: this.tools().filter(
        (tool) => tool.group === group.key && matchesTool(tool, group, this.query()),
      ),
    }))
      .filter((section) => section.tools.length > 0)
      .map((section) => ({
        ...section,
        clickable: section.tools.filter((tool) => !this.locked().has(tool.name)),
      })),
  );
}
