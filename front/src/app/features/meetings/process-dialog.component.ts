import { ChangeDetectionStrategy, Component, computed, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ButtonModule } from 'primeng/button';
import { CheckboxModule } from 'primeng/checkbox';
import { DialogModule } from 'primeng/dialog';
import { PROCESS_STEPS, stepsToRun } from './process-steps';

/** Pick several steps to run again. */
@Component({
  selector: 'ac-process-dialog',
  imports: [FormsModule, ButtonModule, CheckboxModule, DialogModule],
  template: `
    <p-dialog
      header="Run steps again"
      [modal]="true"
      [visible]="visible()"
      (visibleChange)="$event ? null : closed.emit()"
      [style]="{ width: 'min(440px, 96vw)' }"
    >
      <h3 class="group-title">Audio</h3>
      @for (step of audioSteps; track step.key) {
        <label class="step">
          <p-checkbox
            [binary]="true"
            [ngModel]="selected().has(step.key)"
            (ngModelChange)="toggle(step.key, $event)"
            [disabled]="step.key === 'speakers' && selected().has('transcription')"
          />
          <i [class]="step.icon" aria-hidden="true"></i>
          {{ step.label }}
        </label>
      }
      <small class="ac-muted hint"
        >Transcription replaces the text and finds speakers again; “Speakers only” keeps the
        text.</small
      >
      <h3 class="group-title">Notes</h3>
      @for (step of noteSteps; track step.key) {
        <label class="step">
          <p-checkbox
            [binary]="true"
            [ngModel]="selected().has(step.key)"
            (ngModelChange)="toggle(step.key, $event)"
          />
          <i [class]="step.icon" aria-hidden="true"></i>
          {{ step.label }}
        </label>
      }
      <small class="ac-muted hint">Notes not picked are kept as they are.</small>
      <ng-template #footer>
        <p-button label="Cancel" severity="secondary" [text]="true" (onClick)="closed.emit()" />
        <p-button
          [label]="'Run ' + chosen().length + ' step' + (chosen().length === 1 ? '' : 's')"
          icon="pi pi-play"
          [disabled]="chosen().length === 0"
          (onClick)="run.emit(chosen())"
        />
      </ng-template>
    </p-dialog>
  `,
  styles: `
    .group-title {
      margin: 4px 0 6px;
      color: var(--ac-muted);
      font-size: calc(12px * var(--ac-font-scale));
      font-weight: 600;
      text-transform: uppercase;
      letter-spacing: 0.04em;
    }
    .step {
      display: flex;
      align-items: center;
      gap: 10px;
      padding: 5px 0;
      cursor: pointer;
    }
    .hint {
      display: block;
      margin: 2px 0 14px;
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class ProcessDialogComponent {
  /** Dialog shown. */
  readonly visible = input(false);
  /** Closed without running. */
  readonly closed = output();
  /** Steps to run, in order. */
  readonly run = output<string[]>();

  protected readonly audioSteps = PROCESS_STEPS.filter((step) => step.group === 'audio');
  protected readonly noteSteps = PROCESS_STEPS.filter((step) => step.group === 'notes');
  protected readonly selected = signal<ReadonlySet<string>>(new Set());
  protected readonly chosen = computed(() => stepsToRun(this.selected()));

  /**
   * Tick or untick a step.
   *
   * @param key - Step key.
   * @param checked - New state.
   */
  protected toggle(key: string, checked: boolean): void {
    this.selected.update((current) => {
      const next = new Set(current);
      if (checked) {
        next.add(key);
      } else {
        next.delete(key);
      }
      return next;
    });
  }
}
