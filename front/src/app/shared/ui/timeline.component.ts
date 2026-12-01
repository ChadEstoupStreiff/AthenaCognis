import {
  ChangeDetectionStrategy,
  Component,
  computed,
  input,
  output,
  signal,
} from '@angular/core';
import { RouterLink } from '@angular/router';
import type { TimelineEvent, TimelineKind } from '@domain/contracts';
import { viewerCommands } from '../files/file-row';
import { EmptyStateComponent } from './empty-state.component';
import { countByKind, eventDay, groupByMonth, TIMELINE_KINDS } from './timeline-model';

const MONTH_KEY_LENGTH = 7;
const MONTH_LABEL = new Intl.DateTimeFormat(undefined, { month: 'long', year: 'numeric' });

/** Dated files, tasks, time entries and mail of a project or person, grouped by month. */
@Component({
  selector: 'ac-timeline',
  imports: [RouterLink, EmptyStateComponent],
  template: `
    <div class="filters" role="group" aria-label="Event kinds">
      @for (kind of kinds(); track kind.kind) {
        <button
          type="button"
          class="filter"
          [class.on]="!hidden().has(kind.kind)"
          [attr.aria-pressed]="!hidden().has(kind.kind)"
          (click)="toggle(kind.kind)"
        >
          <i [class]="kind.icon" aria-hidden="true"></i>{{ kind.label }}
          <span class="count">{{ kind.count }}</span>
        </button>
      }
    </div>
    @for (month of months(); track month.key) {
      <section class="month">
        <h3>{{ monthLabel(month.key) }}</h3>
        <ol>
          @for (event of month.events; track event.kind + event.ref + event.date) {
            <li [attr.data-kind]="event.kind">
              <span class="day ac-muted">{{ day(event) }}</span>
              <i [class]="iconOf(event)" aria-hidden="true"></i>
              @switch (event.kind) {
                @case ('file') {
                  <a class="title" [routerLink]="viewerCommands(event.ref)">{{ event.title }}</a>
                }
                @case ('mail') {
                  <a class="title" routerLink="/mail" [queryParams]="{ open: event.ref }">{{
                    event.title
                  }}</a>
                }
                @case ('time') {
                  <a
                    class="title"
                    routerLink="/time"
                    [queryParams]="{ month: event.date.slice(0, monthKeyLength) }"
                    >{{ event.title }}</a
                  >
                }
                @default {
                  <button type="button" class="title link" (click)="taskOpen.emit(event.ref)">
                    {{ event.title }}
                  </button>
                }
              }
              @if (event.detail) {
                <span class="detail ac-muted">{{ event.detail }}</span>
              }
            </li>
          }
        </ol>
      </section>
    } @empty {
      <ac-empty-state
        icon="pi pi-history"
        [title]="loading() ? 'Loading…' : 'Nothing dated yet'"
        message="Linked files, tasks, time entries and mail appear here."
      />
    }
  `,
  styles: `
    :host {
      display: block;
    }
    .filters {
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
      margin-bottom: 12px;
    }
    .filter {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 4px 10px;
      border: 1px solid var(--ac-panel-border);
      border-radius: 999px;
      background: transparent;
      color: var(--ac-muted);
      font: inherit;
      font-size: calc(12px * var(--ac-font-scale));
      cursor: pointer;
    }
    .filter.on {
      border-color: var(--p-primary-color);
      color: var(--p-text-color);
      background: color-mix(in srgb, var(--p-primary-color) 10%, transparent);
    }
    .count {
      opacity: 0.7;
    }
    .month h3 {
      position: sticky;
      top: 0;
      margin: 16px 0 6px;
      padding: 4px 0;
      background: var(--p-content-background);
      font-size: calc(13px * var(--ac-font-scale));
      text-transform: capitalize;
    }
    ol {
      margin: 0;
      padding: 0 0 0 12px;
      list-style: none;
      border-left: 2px solid var(--ac-panel-border);
    }
    li {
      display: grid;
      grid-template-columns: 88px 20px minmax(0, 1fr) auto;
      align-items: baseline;
      gap: 8px;
      padding: 5px 0;
      font-size: calc(13px * var(--ac-font-scale));
    }
    li[data-kind='task_done'] i {
      color: var(--p-green-500);
    }
    li[data-kind='task_due'] i {
      color: var(--p-orange-500);
    }
    .title {
      overflow: hidden;
      white-space: nowrap;
      text-overflow: ellipsis;
      color: inherit;
    }
    .link {
      padding: 0;
      border: none;
      background: none;
      font: inherit;
      text-align: left;
      cursor: pointer;
      text-decoration: underline;
      text-decoration-color: var(--ac-panel-border);
    }
    .detail {
      white-space: nowrap;
    }
    @media (max-width: 600px) {
      li {
        grid-template-columns: 20px minmax(0, 1fr) auto;
      }
      .day {
        display: none;
      }
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class TimelineComponent {
  /** Events, newest first. */
  readonly events = input.required<readonly TimelineEvent[]>();
  /** Show "Loading…" instead of the empty message. */
  readonly loading = input(false);
  /** A task title was clicked (task id). */
  readonly taskOpen = output<string>();

  protected readonly hidden = signal<ReadonlySet<TimelineKind>>(new Set());
  protected readonly viewerCommands = viewerCommands;
  protected readonly monthKeyLength = MONTH_KEY_LENGTH;
  protected readonly months = computed(() => groupByMonth(this.events(), this.hidden()));
  protected readonly kinds = computed(() => {
    const counts = countByKind(this.events());
    return (Object.keys(TIMELINE_KINDS) as TimelineKind[])
      .filter((kind) => counts.has(kind))
      .map((kind) => ({ kind, ...TIMELINE_KINDS[kind], count: counts.get(kind) ?? 0 }));
  });

  /**
   * Show or hide a kind.
   *
   * @param kind - Kind.
   */
  protected toggle(kind: TimelineKind): void {
    this.hidden.update((hidden) => {
      const next = new Set(hidden);
      if (!next.delete(kind)) {
        next.add(kind);
      }
      return next;
    });
  }

  /**
   * Month heading.
   *
   * @param key - `YYYY-MM`.
   * @returns Localized month and year.
   */
  protected monthLabel(key: string): string {
    const [year, month] = key.split('-').map(Number);
    return year === undefined || month === undefined
      ? key
      : MONTH_LABEL.format(new Date(year, month - 1, 1));
  }

  /**
   * Day of an event.
   *
   * @param event - Event.
   * @returns `YYYY-MM-DD`.
   */
  protected day(event: TimelineEvent): string {
    return eventDay(event);
  }

  /**
   * Icon of an event.
   *
   * @param event - Event.
   * @returns PrimeIcons class.
   */
  protected iconOf(event: TimelineEvent): string {
    return TIMELINE_KINDS[event.kind].icon;
  }
}
