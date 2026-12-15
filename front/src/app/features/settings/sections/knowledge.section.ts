import {
  ChangeDetectionStrategy,
  Component,
  computed,
  DestroyRef,
  effect,
  inject,
  resource,
  signal,
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ButtonModule } from 'primeng/button';
import { DialogModule } from 'primeng/dialog';
import { InputNumberModule } from 'primeng/inputnumber';
import { ProgressBarModule } from 'primeng/progressbar';
import { ToggleSwitchModule } from 'primeng/toggleswitch';
import type { RagIndexStatus } from '@domain/contracts';
import { ChatApi } from '../../../core/chat/chat.api';
import { modeLabel, TOOL_MODES, ToolChoices, toolOffered } from '../../../core/chat/tool-choices';
import { ToolModePickerComponent } from '../../assistant/tool-mode-picker.component';
import { SettingsSection } from './settings-section';

const STATUS_POLL_MS = 1500;
const PERCENT = 100;

/**
 * Share of the summarized files the retrieval index covers.
 *
 * @param status - Index status.
 * @returns Percentage, 0–100.
 */
export function coverage(status: RagIndexStatus): number {
  return status.indexable === 0
    ? PERCENT
    : Math.round((status.indexed / status.indexable) * PERCENT);
}

/** Assistant settings part: retrieval (RAG) and tools with their approval (later MCP). */
@Component({
  selector: 'ac-knowledge-section',
  imports: [
    FormsModule,
    ButtonModule,
    DialogModule,
    InputNumberModule,
    ProgressBarModule,
    ToggleSwitchModule,
    ToolModePickerComponent,
  ],
  template: `
    <h3 class="subhead" id="knowledge">Retrieval (RAG)</h3>
    <div class="row">
      <div class="label">
        <strong>Retrieval</strong
        ><small class="ac-muted"
          >Off: the assistant's file search matches names and text only, not meaning.</small
        >
      </div>
      <p-toggleswitch
        [ngModel]="ragOn()"
        (ngModelChange)="save('chat_rag_enabled', $event, true)"
        ariaLabel="Retrieval"
      />
    </div>
    @if (ragOn()) {
      <div class="row">
        <div class="label">
          <strong>Index new summaries</strong
          ><small class="ac-muted">Make a file searchable as soon as its summary is ready.</small>
        </div>
        <p-toggleswitch
          [ngModel]="writer.value('chat_rag_auto_index') !== false"
          (ngModelChange)="save('chat_rag_auto_index', $event, true)"
          ariaLabel="Index new summaries"
        />
      </div>
      <div class="row stacked">
        <div class="label">
          <strong>Index</strong>
          @if (status.value(); as current) {
            <small class="ac-muted"
              >{{ current.indexed }} of {{ current.indexable }} summarized files searchable ({{
                percent()
              }}
              %). Files without a summary cannot be found.</small
            >
            @if (current.error) {
              <small class="error">Last build failed: {{ current.error }}</small>
            }
          } @else {
            <small class="ac-muted">Loading…</small>
          }
        </div>
        @if (status.value()?.running) {
          <p-progressbar [value]="buildPercent()" [showValue]="true" />
        } @else {
          <div class="inline">
            <p-button
              label="Index missing files"
              icon="pi pi-database"
              size="small"
              [disabled]="(status.value()?.indexed ?? 0) >= (status.value()?.indexable ?? 0)"
              (onClick)="build()"
            />
          </div>
        }
      </div>
    }

    <h3 class="subhead">Tools</h3>
    <div class="row">
      <div class="label">
        <strong>Tools</strong
        ><small class="ac-muted"
          >Let the assistant look up your files, tasks, time, calendar, mail, people, notes and
          activity, search the web and run code.</small
        >
      </div>
      <p-toggleswitch
        [ngModel]="toolsOn()"
        (ngModelChange)="save('chat_tools_enabled', $event, true)"
        ariaLabel="Tools"
      />
    </div>
    @if (toolsOn()) {
      <div class="row">
        <div class="label">
          <strong>Allow changes</strong
          ><small class="ac-muted"
            >Tools that change your data: tasks, projects, time entries, notes, contacts, tags, mail
            drafts (never sent) and files saved to the library.</small
          >
        </div>
        <p-toggleswitch
          [ngModel]="writeOn()"
          (ngModelChange)="save('chat_tools_allow_write', $event, true)"
          ariaLabel="Allow changes"
        />
      </div>
      <div class="row">
        <div class="label">
          <strong>Native tool calling</strong
          ><small class="ac-muted"
            >Declare tools through the provider's API (more reliable calls). Models that refuse
            tools fall back to written tool blocks automatically.</small
          >
        </div>
        <p-toggleswitch
          [ngModel]="writer.value('chat_native_tools') !== false"
          (ngModelChange)="save('chat_native_tools', $event, true)"
          ariaLabel="Native tool calling"
        />
      </div>
      <div class="row">
        <div class="label">
          <strong>Check the answer</strong
          ><small class="ac-muted"
            >After an answer that used tools, the assistant checks it against your request once and
            fixes what is missing. Off by default: it costs one more model call.</small
          >
        </div>
        <p-toggleswitch
          [ngModel]="writer.value('chat_self_check') === true"
          (ngModelChange)="save('chat_self_check', $event, true)"
          ariaLabel="Check the answer"
        />
      </div>
      <div class="row">
        <div class="label">
          <strong>Answer budget: tokens</strong
          ><small class="ac-muted"
            >Tokens the assistant may write in one answer before it stops (0: no limit). There is no
            limit on tool rounds.</small
          >
        </div>
        <p-inputnumber
          [ngModel]="num('chat_answer_token_budget', 0)"
          (ngModelChange)="save('chat_answer_token_budget', $event ?? 0)"
          [min]="0"
          [step]="1000"
          [showButtons]="true"
          ariaLabel="Answer token budget"
        />
      </div>
      <div class="row">
        <div class="label">
          <strong>Answer budget: minutes</strong
          ><small class="ac-muted">Time one answer may take before it stops (0: no limit).</small>
        </div>
        <p-inputnumber
          [ngModel]="num('chat_answer_minutes', 0)"
          (ngModelChange)="save('chat_answer_minutes', $event ?? 0)"
          [min]="0"
          [showButtons]="true"
          ariaLabel="Answer time budget"
        />
      </div>
      <div class="row">
        <div class="label">
          <strong>Tool modes</strong
          ><small class="ac-muted"
            >{{ modeSummary() }}. Same choices as the composer Tools button.</small
          >
        </div>
        <p-button
          label="Choose tools"
          icon="pi pi-th-large"
          size="small"
          severity="secondary"
          [outlined]="true"
          (onClick)="pickerOpen.set(true)"
        />
      </div>
      <p-dialog
        header="Assistant tools"
        [modal]="true"
        [(visible)]="pickerOpen"
        [style]="{ width: 'min(960px, 96vw)', maxHeight: '90vh' }"
        [dismissableMask]="true"
        appendTo="body"
      >
        <ac-tool-mode-picker
          [tools]="choices.catalog.value() ?? []"
          [locked]="locked()"
          lockedLabel="Off: Allow changes is off"
        />
        <ng-template #footer>
          <p-button label="Done" size="small" (onClick)="pickerOpen.set(false)" />
        </ng-template>
      </p-dialog>
    }
  `,
  styleUrl: './section.scss',
  styles: `
    :host {
      display: contents;
    }
    .subhead,
    .row.stacked {
      grid-column: 1 / -1;
    }
    .error {
      color: var(--p-red-500);
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class KnowledgeSectionComponent extends SettingsSection {
  private readonly chat = inject(ChatApi);
  private readonly statusVersion = signal(0);
  private pollTimer: ReturnType<typeof setTimeout> | null = null;

  protected readonly ragOn = computed(() => this.writer.value('chat_rag_enabled') !== false);
  protected readonly toolsOn = computed(() => this.writer.value('chat_tools_enabled') !== false);
  protected readonly writeOn = computed(
    () => this.writer.value('chat_tools_allow_write') !== false,
  );
  protected readonly status = resource({
    params: () => (this.ragOn() ? this.statusVersion() : undefined),
    loader: () => this.chat.ragStatus(),
  });
  protected readonly choices = inject(ToolChoices);
  protected readonly pickerOpen = signal(false);
  /** Count of offered tools per mode, e.g. "5 auto · 3 ask first · 1 disabled". */
  protected readonly modeSummary = computed(() => {
    const modes = this.choices.offered().map((tool) => this.choices.mode(tool.name));
    return TOOL_MODES.map(
      (option) =>
        `${modes.filter((mode) => mode === option.value).length} ${modeLabel(option.value).toLowerCase()}`,
    )
      .reverse()
      .join(' · ');
  });
  /** Tools shown but not offered with the current switches (write tools when changes are off). */
  protected readonly locked = computed<ReadonlySet<string>>(
    () =>
      new Set(
        (this.choices.catalog.value() ?? [])
          .filter((tool) => !toolOffered(tool, this.toolsOn(), this.writeOn()))
          .map((tool) => tool.name),
      ),
  );
  protected readonly percent = computed(() => {
    const current = this.status.value();
    return current === undefined ? 0 : coverage(current);
  });
  protected readonly buildPercent = computed(() => {
    const current = this.status.value();
    return current === undefined || current.total === 0
      ? 0
      : Math.round((current.done / current.total) * PERCENT);
  });

  /** Poll the index status while a build runs. */
  constructor() {
    super();
    effect(() => {
      if (this.status.value()?.running === true) {
        this.schedulePoll();
      }
    });
    inject(DestroyRef).onDestroy(() => {
      this.clearPoll();
    });
  }

  /** Start indexing the missing files. */
  protected async build(): Promise<void> {
    this.status.set(await this.chat.buildRagIndex());
  }

  /** Reload the status after a short delay. */
  private schedulePoll(): void {
    this.clearPoll();
    this.pollTimer = setTimeout(() => {
      this.statusVersion.update((version) => version + 1);
    }, STATUS_POLL_MS);
  }

  /** Cancel a pending status reload. */
  private clearPoll(): void {
    if (this.pollTimer !== null) {
      clearTimeout(this.pollTimer);
      this.pollTimer = null;
    }
  }
}
