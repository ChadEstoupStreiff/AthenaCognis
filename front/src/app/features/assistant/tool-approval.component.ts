import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  input,
  linkedSignal,
  output,
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ConfirmationService } from 'primeng/api';
import { ButtonModule } from 'primeng/button';
import { CheckboxModule } from 'primeng/checkbox';
import { InputTextModule } from 'primeng/inputtext';
import { TextareaModule } from 'primeng/textarea';
import type {
  AssistantTool,
  ChatPendingCall,
  ChatToolDecision,
  ToolArgumentValue,
} from '@domain/contracts';
import {
  type CallField,
  type CallValues,
  callFields,
  changedArguments,
  humanize,
  initialValues,
  missingFields,
  parseLines,
  parseList,
} from './tool-call-form';

/** Editable view of one pending call. */
interface CallForm {
  readonly call: ChatPendingCall;
  readonly title: string;
  readonly fields: readonly CallField[];
}

/** Ask-first card: each call the assistant wants to run as an editable form, ticked by default. */
@Component({
  selector: 'ac-tool-approval',
  imports: [FormsModule, ButtonModule, CheckboxModule, InputTextModule, TextareaModule],
  template: `
    <section class="approval" aria-label="Tool calls waiting for approval">
      <h4><i class="pi pi-lock" aria-hidden="true"></i> The assistant wants to run</h4>
      @for (form of forms(); track $index; let index = $index) {
        @let isOn = approved()[index] ?? true;
        @let locked = sending() || !isOn;
        <article class="call" [class.off]="!isOn">
          <header>
            <p-checkbox
              [binary]="true"
              [inputId]="'tool-call-' + index"
              [ngModel]="isOn"
              (ngModelChange)="toggle(index, $event)"
              [disabled]="sending()"
            />
            <label class="title" [for]="'tool-call-' + index">
              <strong>{{ form.title }}</strong>
              <code>{{ form.call.name }}</code>
            </label>
            @if (edited()[index]) {
              <span class="edited">Edited</span>
            }
          </header>
          @if (form.call.reason) {
            <p class="reason">
              <i class="pi pi-shield" aria-hidden="true"></i> {{ form.call.reason }}
            </p>
          }
          @if (form.fields.length > 0) {
            <div class="fields">
              @for (field of form.fields; track field.name) {
                @let value = values()[index]?.[field.name] ?? null;
                <div
                  class="field"
                  [class.wide]="field.long"
                  role="group"
                  [attr.aria-label]="field.label"
                >
                  <span class="label"
                    >{{ field.label }}
                    @if (field.required) {
                      <span class="required" aria-label="required">*</span>
                    }
                  </span>
                  @switch (field.type) {
                    @case ('boolean') {
                      <p-checkbox
                        [binary]="true"
                        [ariaLabel]="field.label"
                        [ngModel]="value === true"
                        (ngModelChange)="setValue(index, field.name, $event)"
                        [disabled]="locked"
                        [attr.aria-label]="field.label"
                      />
                    }
                    @case ('string[]') {
                      @if (field.long) {
                        <textarea
                          pTextarea
                          [autoResize]="true"
                          [rows]="4"
                          placeholder="One per line"
                          [ngModel]="linesText(value)"
                          (ngModelChange)="setValue(index, field.name, parseLines($event))"
                          [disabled]="locked"
                          [attr.aria-label]="field.label"
                        ></textarea>
                      } @else {
                        <input
                          pInputText
                          placeholder="Comma-separated"
                          [ngModel]="listText(value)"
                          (ngModelChange)="setValue(index, field.name, parseList($event))"
                          [disabled]="locked"
                          [attr.aria-label]="field.label"
                        />
                      }
                    }
                    @case ('string') {
                      @if (field.long) {
                        <textarea
                          pTextarea
                          [autoResize]="true"
                          [rows]="3"
                          [ngModel]="value ?? ''"
                          (ngModelChange)="setValue(index, field.name, $event)"
                          [disabled]="locked"
                          [attr.aria-label]="field.label"
                        ></textarea>
                      } @else {
                        <input
                          pInputText
                          [ngModel]="value ?? ''"
                          (ngModelChange)="setValue(index, field.name, $event)"
                          [disabled]="locked"
                          [attr.aria-label]="field.label"
                        />
                      }
                    }
                    @default {
                      <input
                        pInputText
                        type="number"
                        [ngModel]="value"
                        (ngModelChange)="setValue(index, field.name, $event)"
                        [disabled]="locked"
                        [attr.aria-label]="field.label"
                      />
                    }
                  }
                  @if (field.description) {
                    <small class="ac-muted">{{ field.description }}</small>
                  }
                </div>
              }
            </div>
          } @else {
            <small class="ac-muted">No arguments.</small>
          }
        </article>
      }
      @if (missing().length > 0) {
        <p class="missing">
          <i class="pi pi-exclamation-circle" aria-hidden="true"></i> Fill in:
          {{ missing().join(', ') }}
        </p>
      }
      <div class="actions">
        <p-button
          label="Deny all"
          severity="secondary"
          [text]="true"
          size="small"
          [disabled]="sending()"
          (onClick)="send(false)"
        />
        <p-button
          label="Auto until end of message"
          icon="pi pi-forward"
          severity="secondary"
          [outlined]="true"
          size="small"
          [disabled]="sending() || missing().length > 0"
          (onClick)="confirmAutoApprove()"
        />
        <p-button
          [label]="'Run ' + selectedCount() + ' of ' + calls().length"
          icon="pi pi-play"
          size="small"
          [loading]="sending()"
          [disabled]="missing().length > 0"
          (onClick)="send(true)"
        />
      </div>
    </section>
  `,
  styles: `
    .approval {
      display: flex;
      flex-direction: column;
      gap: 8px;
      margin-bottom: 8px;
      padding: 10px 12px;
      border: 1px solid var(--p-primary-color);
      border-radius: 10px;
      background: color-mix(in srgb, var(--p-primary-color) 6%, transparent);
    }
    h4 {
      margin: 0;
      font-size: calc(13px * var(--ac-font-scale));
    }
    .call {
      display: flex;
      flex-direction: column;
      gap: 8px;
      padding: 10px;
      border: 1px solid var(--ac-panel-border);
      border-radius: 8px;
      background: var(--ac-panel-background);
    }
    .call.off {
      opacity: 0.55;
    }
    header {
      display: flex;
      align-items: center;
      gap: 8px;
    }
    .title {
      display: flex;
      flex: 1;
      flex-wrap: wrap;
      align-items: baseline;
      gap: 6px;
      min-width: 0;
      cursor: pointer;
    }
    .title code {
      font-size: calc(11px * var(--ac-font-scale));
      color: var(--ac-muted);
    }
    .edited {
      padding: 1px 8px;
      border-radius: 999px;
      background: color-mix(in srgb, var(--p-primary-color) 18%, transparent);
      color: var(--p-primary-color);
      font-size: calc(11px * var(--ac-font-scale));
    }
    .reason {
      display: flex;
      gap: 6px;
      margin: 0;
      padding: 6px 8px;
      border-radius: 6px;
      background: color-mix(in srgb, var(--p-orange-500) 14%, transparent);
      font-size: calc(12px * var(--ac-font-scale));
      word-break: break-word;
    }
    .fields {
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
      gap: 10px;
    }
    .field {
      display: flex;
      flex-direction: column;
      gap: 4px;
      min-width: 0;
      font-size: calc(12px * var(--ac-font-scale));
    }
    .field.wide {
      grid-column: 1 / -1;
    }
    .field input,
    .field textarea {
      width: 100%;
    }
    .label {
      font-weight: 600;
    }
    .required,
    .missing {
      color: var(--p-red-500);
    }
    .missing {
      display: flex;
      align-items: center;
      gap: 6px;
      margin: 0;
      font-size: calc(12px * var(--ac-font-scale));
    }
    .actions {
      display: flex;
      flex-wrap: wrap;
      justify-content: flex-end;
      gap: 8px;
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class ToolApprovalComponent {
  /** Calls waiting for approval. */
  readonly calls = input.required<readonly ChatPendingCall[]>();
  /** Every assistant tool (gives each call its declared arguments). */
  readonly catalog = input<readonly AssistantTool[]>([]);
  /** Decision per call, in order, and whether later calls of this answer run without asking. */
  readonly decide = output<ChatToolDecision>();

  private readonly confirm = inject(ConfirmationService);

  protected readonly forms = computed<readonly CallForm[]>(() =>
    this.calls().map((call) => ({
      call,
      title: humanize(call.name),
      fields: callFields(
        call,
        this.catalog().find((tool) => tool.name === call.name),
      ),
    })),
  );
  protected readonly approved = linkedSignal<readonly boolean[]>(() =>
    this.calls().map(() => true),
  );
  /** Values per call, reset when a new question arrives. */
  protected readonly values = linkedSignal<readonly CallValues[]>(() =>
    this.forms().map((form) => initialValues(form.call, form.fields)),
  );
  /** Edited arguments per call, `null` when unchanged. */
  private readonly edits = computed(() =>
    this.forms().map((form, index) =>
      changedArguments(form.call, form.fields, this.values()[index] ?? {}),
    ),
  );
  protected readonly edited = computed(() => this.edits().map((edit) => edit !== null));
  /** Required fields left empty in ticked calls. */
  protected readonly missing = computed(() =>
    this.forms().flatMap((form, index) =>
      (this.approved()[index] ?? true)
        ? missingFields(form.fields, this.values()[index] ?? {})
        : [],
    ),
  );
  /** Reset for each new question (a following round reuses this card). */
  protected readonly sending = linkedSignal({ source: this.calls, computation: () => false });
  protected readonly selectedCount = computed(
    () => this.approved().filter((approved) => approved).length,
  );
  protected readonly parseList = parseList;
  protected readonly parseLines = parseLines;

  /**
   * Tick or untick one call.
   *
   * @param index - Call position.
   * @param on - Approved.
   */
  protected toggle(index: number, on: boolean): void {
    this.approved.update((approved) =>
      approved.map((value, position) => (position === index ? on : value)),
    );
  }

  /**
   * Change one argument of one call.
   *
   * @param index - Call position.
   * @param name - Argument name.
   * @param value - New value.
   */
  protected setValue(index: number, name: string, value: ToolArgumentValue): void {
    this.values.update((values) =>
      values.map((current, position) =>
        position === index ? { ...current, [name]: value } : current,
      ),
    );
  }

  /**
   * List value with one item per line.
   *
   * @param value - Field value.
   * @returns Text.
   */
  protected linesText(value: ToolArgumentValue): string {
    return Array.isArray(value) ? value.join('\n') : '';
  }

  /**
   * List value as comma-separated text.
   *
   * @param value - Field value.
   * @returns Text.
   */
  protected listText(value: ToolArgumentValue): string {
    return Array.isArray(value) ? value.join(', ') : '';
  }

  /**
   * Send the decisions.
   *
   * @param useSelection - `true`: ticked calls run; `false`: every call is declined.
   */
  protected send(useSelection: boolean): void {
    this.sending.set(true);
    const approved = useSelection ? [...this.approved()] : this.calls().map(() => false);
    this.decide.emit(this.decision(approved, false));
  }

  /** Ask for confirmation, then run these calls and every later one of this answer without asking. */
  protected confirmAutoApprove(): void {
    this.confirm.confirm({
      header: 'Run tools automatically',
      message:
        'Run these calls and every other tool call of this answer without asking? ' +
        'Changes asked for after the assistant read outside content (web, mail, files) still ask. ' +
        'Ask first comes back with your next message.',
      icon: 'pi pi-exclamation-triangle',
      acceptButtonProps: { label: 'Run automatically' },
      rejectButtonProps: { label: 'Cancel', severity: 'secondary', text: true },
      accept: () => {
        this.sending.set(true);
        this.decide.emit(
          this.decision(
            this.calls().map(() => true),
            true,
          ),
        );
      },
    });
  }

  /**
   * Build the decision, with the edited arguments of the approved calls when any changed.
   *
   * @param approved - Approval per call.
   * @param autoApproveRest - Run later calls without asking.
   * @returns Decision.
   */
  private decision(approved: readonly boolean[], autoApproveRest: boolean): ChatToolDecision {
    const edits = this.edits().map((edit, index) => ((approved[index] ?? false) ? edit : null));
    return edits.some((edit) => edit !== null)
      ? { approved, autoApproveRest, arguments: edits }
      : { approved, autoApproveRest };
  }
}
