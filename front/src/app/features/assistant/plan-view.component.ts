import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';
import type { ChatPlanStep } from '@domain/contracts';

/** Icon and label per step status. */
const STATUS_VIEW: Readonly<Record<ChatPlanStep['status'], { icon: string; label: string }>> = {
  pending: { icon: 'pi pi-circle', label: 'To do' },
  in_progress: { icon: 'pi pi-spin pi-spinner', label: 'In progress' },
  done: { icon: 'pi pi-check-circle', label: 'Done' },
  skipped: { icon: 'pi pi-minus-circle', label: 'Skipped' },
};

/** Checklist of a plan-mode answer: live while it runs, then stored with it. */
@Component({
  selector: 'ac-plan-view',
  template: `
    <section class="plan" aria-label="Plan">
      <h4>
        <i class="pi pi-list-check" aria-hidden="true"></i> Plan
        <span class="ac-muted">{{ progress() }}</span>
      </h4>
      <ol>
        @for (step of steps(); track $index) {
          <li [attr.data-status]="step.status">
            <i [class]="view[step.status].icon" [attr.aria-label]="view[step.status].label"></i>
            <span class="text"
              >{{ step.text }}
              @if (step.note) {
                <small class="ac-muted">{{ step.note }}</small>
              }
            </span>
          </li>
        }
      </ol>
    </section>
  `,
  styles: `
    .plan {
      margin-bottom: 8px;
      padding: 8px 10px;
      border: 1px solid var(--ac-panel-border);
      border-radius: 10px;
      font-size: calc(13px * var(--ac-font-scale));
    }
    h4 {
      display: flex;
      gap: 6px;
      align-items: center;
      margin: 0 0 6px;
      font-size: calc(13px * var(--ac-font-scale));
    }
    ol {
      display: flex;
      flex-direction: column;
      gap: 4px;
      margin: 0;
      padding: 0;
      list-style: none;
    }
    li {
      display: flex;
      gap: 8px;
      align-items: flex-start;
    }
    li i {
      margin-top: 3px;
      color: var(--ac-muted);
    }
    li[data-status='done'] i {
      color: var(--p-green-500);
    }
    li[data-status='in_progress'] i {
      color: var(--p-primary-color);
    }
    li[data-status='skipped'] .text {
      text-decoration: line-through;
      opacity: 0.6;
    }
    .text {
      display: flex;
      flex-direction: column;
      min-width: 0;
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class PlanViewComponent {
  /** Steps in order. */
  readonly steps = input.required<readonly ChatPlanStep[]>();
  protected readonly view = STATUS_VIEW;
  /** `2/5 done`. */
  protected readonly progress = computed(() => {
    const steps = this.steps();
    const finished = steps.filter((step) => step.status === 'done' || step.status === 'skipped');
    return `${finished.length}/${steps.length} done`;
  });
}
