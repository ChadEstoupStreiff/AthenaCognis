import { ChangeDetectionStrategy, Component, input } from '@angular/core';
import { ProgressBarModule } from 'primeng/progressbar';
import type { PassProgress } from '../../core/meetings/meetings.api';
import { timeLeft } from './meeting-view';

const PERCENT = 100;
let nextId = 0;

/** Progress of a background step: stage, step X/Y, bar, percentage and time left. */
@Component({
  selector: 'ac-pass-progress',
  imports: [ProgressBarModule],
  template: `
    <div class="pass" role="status">
      <div class="pass-head">
        <strong
          >{{ progress()?.stage ?? waiting() }}
          @if (progress()?.step; as step) {
            <span class="step" tabindex="0" [attr.aria-describedby]="listId">
              {{ step }}/{{ progress()?.steps }}
              <ol class="steps" [id]="listId" role="tooltip">
                @for (label of progress()?.plan ?? []; track $index) {
                  <li [class.done]="$index + 1 < step" [class.current]="$index + 1 === step">
                    <i
                      [class]="
                        $index + 1 < step
                          ? 'pi pi-check'
                          : $index + 1 === step
                            ? 'pi pi-spin pi-spinner'
                            : 'pi pi-circle'
                      "
                      aria-hidden="true"
                    ></i>
                    {{ label }}
                  </li>
                }
              </ol>
            </span>
          }
        </strong>
        @if (progress(); as current) {
          <span class="ac-muted">
            @if (current.fraction !== null) {
              {{ percent(current.fraction) }} % ·
            }
            {{ timeLeft(current.eta_seconds) }}
          </span>
        }
      </div>
      <p-progressbar
        [value]="percent(progress()?.fraction ?? 0)"
        [mode]="(progress()?.fraction ?? null) === null ? 'indeterminate' : 'determinate'"
        [showValue]="false"
      />
      <small class="ac-muted">{{ hint() }}</small>
    </div>
  `,
  styleUrl: './pass-progress.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class PassProgressComponent {
  /** Progress, `null` before the step reports anything. */
  readonly progress = input<PassProgress | null>(null);
  /** Title before the first report. */
  readonly waiting = input('Waiting in the queue');
  /** Line under the bar. */
  readonly hint = input('');
  protected readonly timeLeft = timeLeft;
  /** Id of the step list (two panels can show at once). */
  protected readonly listId = `pass-steps-${nextId++}`;

  /**
   * Percentage of a fraction.
   *
   * @param fraction - 0–1.
   * @returns Whole percent.
   */
  protected percent(fraction: number): number {
    return Math.round(fraction * PERCENT);
  }
}
