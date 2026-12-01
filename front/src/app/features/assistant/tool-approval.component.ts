import {
  ChangeDetectionStrategy,
  Component,
  computed,
  input,
  linkedSignal,
  output,
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ButtonModule } from 'primeng/button';
import { CheckboxModule } from 'primeng/checkbox';
import type { ChatPendingCall } from '@domain/contracts';

/**
 * Arguments of a call as `key: value` lines.
 *
 * @param call - Pending call.
 * @returns One line per argument.
 */
export function argumentLines(call: ChatPendingCall): string[] {
  return Object.entries(call.arguments).map(
    ([key, value]) => `${key}: ${typeof value === 'string' ? value : JSON.stringify(value)}`,
  );
}

/** Ask-first card: the tool calls the assistant wants to run, ticked by default. */
@Component({
  selector: 'ac-tool-approval',
  imports: [FormsModule, ButtonModule, CheckboxModule],
  template: `
    <section class="approval" aria-label="Tool calls waiting for approval">
      <h4><i class="pi pi-lock" aria-hidden="true"></i> The assistant wants to run</h4>
      @for (call of calls(); track $index; let index = $index) {
        <label class="call">
          <p-checkbox
            [binary]="true"
            [ngModel]="approved()[index] ?? true"
            (ngModelChange)="toggle(index, $event)"
            [disabled]="sending()"
          />
          <span class="text">
            <code>{{ call.name }}</code>
            @for (line of lines(call); track $index) {
              <small>{{ line }}</small>
            } @empty {
              <small class="ac-muted">no arguments</small>
            }
          </span>
        </label>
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
          [label]="'Run ' + selectedCount() + ' of ' + calls().length"
          icon="pi pi-play"
          size="small"
          [loading]="sending()"
          (onClick)="send(true)"
        />
      </div>
    </section>
  `,
  styles: `
    .approval {
      display: flex;
      flex-direction: column;
      gap: 6px;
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
      align-items: flex-start;
      gap: 8px;
      cursor: pointer;
    }
    .text {
      display: flex;
      flex-direction: column;
      min-width: 0;
      font-size: calc(12px * var(--ac-font-scale));
      word-break: break-word;
    }
    .actions {
      display: flex;
      justify-content: flex-end;
      gap: 8px;
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class ToolApprovalComponent {
  /** Calls waiting for approval. */
  readonly calls = input.required<readonly ChatPendingCall[]>();
  /** Decision per call, in order. */
  readonly decide = output<boolean[]>();

  protected readonly approved = linkedSignal<readonly boolean[]>(() =>
    this.calls().map(() => true),
  );
  /** Reset for each new question (a following round reuses this card). */
  protected readonly sending = linkedSignal({ source: this.calls, computation: () => false });
  protected readonly selectedCount = computed(
    () => this.approved().filter((approved) => approved).length,
  );
  protected readonly lines = argumentLines;

  /**
   * Tick or untick one call.
   *
   * @param index - Call position.
   * @param on - Approved.
   */
  protected toggle(index: number, on: boolean): void {
    this.approved.update((approved) => approved.map((value, position) => (position === index ? on : value)));
  }

  /**
   * Send the decisions.
   *
   * @param useSelection - `true`: ticked calls run; `false`: every call is declined.
   */
  protected send(useSelection: boolean): void {
    this.sending.set(true);
    this.decide.emit(useSelection ? [...this.approved()] : this.calls().map(() => false));
  }
}
