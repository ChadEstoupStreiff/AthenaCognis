import { ChangeDetectionStrategy, Component, computed, inject } from '@angular/core';
import { RouterLink } from '@angular/router';
import { ButtonModule } from 'primeng/button';
import { PopoverModule } from 'primeng/popover';
import { ProgressBarModule } from 'primeng/progressbar';
import { TooltipModule } from 'primeng/tooltip';
import { JOB_SERVICE_LABELS, LABELLED_JOB_SERVICES } from '@domain/contracts';
import { fileNameOf } from '@domain/files';
import { JobsStore } from '../jobs/jobs.store';
import { TriathleteComponent } from './triathlete.component';

const PERCENT = 100;
const MAX_OPERATIONS = 8;
/** Lifts the panel above the handheld dock and menu sheet (z-index 1001), where it also opens. */
const OVERLAY_LIFT = 100;

/** Rail (and handheld menu) button with background jobs and front-side operations. */
@Component({
  selector: 'ac-jobs-indicator',
  imports: [
    RouterLink,
    ButtonModule,
    PopoverModule,
    ProgressBarModule,
    TooltipModule,
    TriathleteComponent,
  ],
  templateUrl: './jobs-indicator.component.html',
  styleUrl: './jobs-indicator.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class JobsIndicatorComponent {
  protected readonly jobs = inject(JobsStore);
  protected readonly labels = JOB_SERVICE_LABELS;
  protected readonly overlayLift = OVERLAY_LIFT;

  protected readonly services = computed(() => this.jobs.overview.value()?.services ?? []);
  protected readonly operations = computed(() => this.jobs.operations().slice(0, MAX_OPERATIONS));
  protected readonly running = computed(
    () => this.operations().filter((operation) => operation.status === 'running').length,
  );
  protected readonly active = computed(
    () => (this.jobs.overview.value()?.activeCount ?? 0) + this.running(),
  );
  protected readonly dead = computed(() =>
    this.services().some((service) => service.health === 'DEAD'),
  );

  /**
   * Name of the item being processed (mail jobs report a subject, others a path).
   *
   * @param service - Job service.
   * @param running - Path or mail subject.
   * @returns Name.
   */
  protected runningName(service: string, running: string): string {
    return LABELLED_JOB_SERVICES.has(service) ? running : fileNameOf(running);
  }

  /**
   * Progress percentage of an operation.
   *
   * @param done - Done steps.
   * @param total - Total steps.
   * @returns Percentage.
   */
  protected percent(done: number, total: number): number {
    return total === 0 ? 0 : Math.round((done / total) * PERCENT);
  }
}
