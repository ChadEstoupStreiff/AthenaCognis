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
import { InputNumberModule } from 'primeng/inputnumber';
import { ProgressBarModule } from 'primeng/progressbar';
import { SelectButtonModule } from 'primeng/selectbutton';
import { SliderModule } from 'primeng/slider';
import { ToggleSwitchModule } from 'primeng/toggleswitch';
import type { AssistantTool, RagIndexStatus } from '@domain/contracts';
import { ChatApi } from '../../../core/chat/chat.api';
import { APPROVAL_OPTIONS, ToolChoices, toolOffered } from '../../../core/chat/tool-choices';
import { SettingsSection } from './settings-section';

const STATUS_POLL_MS = 1500;
const PERCENT = 100;
const DEFAULT_TOP_K = 5;
const DEFAULT_THRESHOLD = 0.4;
const DEFAULT_ROUNDS = 5;

/**
 * Share of the summarized files the retrieval index covers.
 *
 * @param status - Index status.
 * @returns Percentage, 0–100.
 */
export function coverage(status: RagIndexStatus): number {
  return status.indexable === 0 ? PERCENT : Math.round((status.indexed / status.indexable) * PERCENT);
}

/** Assistant settings part: retrieval (RAG) and tools with their approval (later MCP). */
@Component({
  selector: 'ac-knowledge-section',
  imports: [
    FormsModule,
    ButtonModule,
    InputNumberModule,
    ProgressBarModule,
    SelectButtonModule,
    SliderModule,
    ToggleSwitchModule,
  ],
  template: `
    <h3 class="subhead" id="knowledge">Retrieval (RAG)</h3>
      <div class="row">
        <div class="label">
          <strong>Retrieval</strong
          ><small class="ac-muted">Off: the assistant never adds files found by search.</small>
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
            <strong>Auto-add related files</strong
            ><small class="ac-muted"
              >Before each answer, add the files most similar to the question.</small
            >
          </div>
          <p-toggleswitch
            [ngModel]="flag('chat_rag_enabled_default')"
            (ngModelChange)="save('chat_rag_enabled_default', $event, true)"
            ariaLabel="Auto-add related files"
          />
        </div>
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
        <div class="row">
          <div class="label">
            <strong>Retrieved files</strong
            ><small class="ac-muted">Maximum files added per question.</small>
          </div>
          <p-inputnumber
            [ngModel]="num('chat_rag_top_k', defaultTopK)"
            (ngModelChange)="save('chat_rag_top_k', $event ?? defaultTopK)"
            [min]="1"
            [max]="50"
            [showButtons]="true"
            ariaLabel="Retrieved files"
          />
        </div>
        <div class="row">
          <div class="label">
            <strong>Retrieval similarity</strong
            ><small class="ac-muted"
              >Minimum similarity ({{
                num('chat_rag_similarity_threshold', defaultThreshold).toFixed(2)
              }}).</small
            >
          </div>
          <p-slider
            class="slider"
            [ngModel]="num('chat_rag_similarity_threshold', defaultThreshold)"
            (ngModelChange)="save('chat_rag_similarity_threshold', $event)"
            [min]="0"
            [max]="1"
            [step]="0.05"
            ariaLabel="Retrieval similarity"
          />
        </div>
        <div class="row stacked">
          <div class="label">
            <strong>Index</strong>
            @if (status.value(); as current) {
              <small class="ac-muted"
                >{{ current.indexed }} of {{ current.indexable }} summarized files searchable
                ({{ percent() }} %). Files without a summary cannot be found.</small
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
            >Let the assistant look up files, tasks, time, people and mail.</small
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
            ><small class="ac-muted">Create tasks, log time and link files when asked.</small>
          </div>
          <p-toggleswitch
            [ngModel]="writeOn()"
            (ngModelChange)="save('chat_tools_allow_write', $event, true)"
            ariaLabel="Allow changes"
          />
        </div>
        <div class="row">
          <div class="label">
            <strong>Tool rounds</strong
            ><small class="ac-muted">Lookups per answer before it is given as is.</small>
          </div>
          <p-inputnumber
            [ngModel]="num('chat_tools_max_rounds', defaultRounds)"
            (ngModelChange)="save('chat_tools_max_rounds', $event ?? defaultRounds)"
            [min]="1"
            [max]="20"
            [showButtons]="true"
            ariaLabel="Tool rounds"
          />
        </div>
        <p class="ac-muted intro">
          Ticked tools are offered to the assistant; Ask first waits for your approval before a
          call runs. Same choices as the composer Tools button.
        </p>
        <ul class="tool-list">
          @for (tool of choices.catalog.value() ?? []; track tool.name) {
            <li [class.off]="!offered(tool)">
              <p-toggleswitch
                [ngModel]="offered(tool) && !choices.disabled().has(tool.name)"
                (ngModelChange)="choices.setTool(tool.name, $event)"
                [disabled]="!offered(tool)"
                [ariaLabel]="tool.name"
              />
              <i
                [class]="tool.group === 'edit' ? 'pi pi-pencil' : 'pi pi-search'"
                aria-hidden="true"
              ></i>
              <span class="tool-text">
                <code>{{ tool.name }}</code>
                <small class="ac-muted">{{ tool.description }}</small>
              </span>
              <p-selectbutton
                [options]="approvalOptions"
                optionLabel="label"
                optionValue="value"
                [allowEmpty]="false"
                [ngModel]="choices.approval(tool.name)"
                (ngModelChange)="choices.setApproval(tool.name, $event)"
                [disabled]="!offered(tool) || choices.disabled().has(tool.name)"
                size="small"
                [ariaLabel]="'Approval of ' + tool.name"
              />
            </li>
          }
        </ul>
      }
  `,
  styleUrl: './section.scss',
  styles: `
    :host {
      display: contents;
    }
    .subhead,
    .intro,
    .tool-list,
    .row.stacked {
      grid-column: 1 / -1;
    }
    .tool-text {
      display: flex;
      flex: 1;
      flex-direction: column;
      min-width: 0;
    }
    .tool-list {
      display: flex;
      flex-direction: column;
      gap: 4px;
      margin: 8px 0 0;
      padding: 0;
      list-style: none;
      font-size: calc(13px * var(--ac-font-scale));
    }
    .tool-list li {
      display: flex;
      align-items: center;
      gap: 10px;
      padding: 6px 0;
      border-top: 1px solid var(--ac-panel-border);
    }
    .tool-list li.off {
      opacity: 0.45;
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

  protected readonly defaultTopK = DEFAULT_TOP_K;
  protected readonly defaultThreshold = DEFAULT_THRESHOLD;
  protected readonly defaultRounds = DEFAULT_ROUNDS;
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
  protected readonly approvalOptions = [...APPROVAL_OPTIONS];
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

  /**
   * Whether a tool is offered with the current switches.
   *
   * @param tool - Tool.
   * @returns `true` when offered.
   */
  protected offered(tool: AssistantTool): boolean {
    return toolOffered(tool, this.toolsOn(), this.writeOn());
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
