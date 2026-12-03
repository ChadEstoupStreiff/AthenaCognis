import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  input,
  output,
  resource,
} from '@angular/core';
import type { JobState } from '@domain/contracts';
import { ActivityGenerationApi } from '../../core/activity/activity-generation.api';
import { DataSync } from '../../core/state/data-sync.service';
import {
  groupGenerationsByDay,
  recentGenerations,
  type RecentGeneration,
} from './recent-generations';

/** Icon of each run state. */
const STATE_ICONS: Readonly<Record<JobState, string>> = {
  PENDING: 'pi pi-clock',
  IN_PROGRESS: 'pi pi-spin pi-spinner',
  COMPLETED: 'pi pi-bolt',
  FAILED: 'pi pi-exclamation-triangle',
};

/** Latest Activity generations, grouped by day like the post-it list. */
@Component({
  selector: 'ac-recent-generations',
  template: `
    <nav class="list ac-panel" aria-label="Recent generations">
      <h2><i class="pi pi-history" aria-hidden="true"></i> Recent generations</h2>
      @for (group of days(); track group.day) {
        <h3 class="day">{{ group.day }}</h3>
        @for (item of group.items; track item.key) {
          <a
            class="row"
            [class.active]="item.key === activeKey()"
            [class]="'state-' + item.state"
            (click)="opened.emit(item)"
            (keydown.enter)="opened.emit(item)"
            tabindex="0"
          >
            <i [class]="stateIcon(item)" aria-hidden="true" [title]="item.state"></i>
            <span class="name">{{ item.label }}</span>
          </a>
        }
      } @empty {
        <p class="ac-muted empty">
          {{ tasks.isLoading() ? 'Loading…' : 'Nothing generated yet.' }}
        </p>
      }
    </nav>
  `,
  styles: `
    :host {
      display: block;
    }
    .list {
      display: flex;
      flex-direction: column;
      gap: 2px;
      padding: 14px 10px;
    }
    h2 {
      display: flex;
      align-items: center;
      gap: 8px;
      margin: 0 10px 8px;
      font-size: calc(16px * var(--ac-font-scale));
    }
    .day {
      margin: 10px 10px 2px;
      font-size: calc(12px * var(--ac-font-scale));
      font-weight: 600;
      color: var(--ac-muted);
    }
    .row {
      display: flex;
      align-items: center;
      gap: 8px;
      padding: 7px 10px;
      border-radius: 8px;
      color: var(--p-text-color);
      text-decoration: none;
      cursor: pointer;
    }
    .row:hover {
      background: var(--p-content-hover-background);
    }
    .row.active {
      background: color-mix(in srgb, var(--p-primary-color) 12%, transparent);
      color: var(--p-primary-color);
    }
    .row i {
      color: var(--ac-muted);
    }
    .row.state-COMPLETED i {
      color: #f5b700;
    }
    .row.state-FAILED i {
      color: var(--p-red-500);
    }
    .name {
      flex: 1 1 auto;
      min-width: 0;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    .empty {
      margin: 4px 10px;
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class RecentGenerationsComponent {
  private readonly api = inject(ActivityGenerationApi);
  private readonly sync = inject(DataSync);

  /** Job key of the shown period, highlighted. */
  readonly activeKey = input<string | null>(null);
  /** Generation picked in the list. */
  readonly opened = output<RecentGeneration>();

  protected readonly tasks = resource({
    params: () => this.sync.version('generation')(),
    loader: () => this.api.tasks(),
  });
  protected readonly days = computed(() =>
    groupGenerationsByDay(recentGenerations(this.tasks.hasValue() ? this.tasks.value() : [])),
  );

  /**
   * Icon of a generation's latest run.
   *
   * @param item - Generation.
   * @returns PrimeIcons classes.
   */
  protected stateIcon(item: RecentGeneration): string {
    return STATE_ICONS[item.state];
  }
}
