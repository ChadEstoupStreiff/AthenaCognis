import { ChangeDetectionStrategy, Component, input, output } from '@angular/core';
import { DatePipe } from '@angular/common';
import { RouterLink } from '@angular/router';
import { TagModule } from 'primeng/tag';
import type { LinkedMeeting, LinkedRecord, LinkedTask } from '../../core/people/contacts.api';
import { STATUS_LOOK } from '../meetings/meeting-view';
import { priorityOf } from '../work/work-model';

const ISO_DATE_LENGTH = 10;
const MONTH_LENGTH = 7;

/** Which linked items a tab lists. */
export type PersonLinkKind = 'tasks' | 'time' | 'meetings';

/**
 * Day part of an ISO moment.
 *
 * @param moment - ISO date or date-time.
 * @returns `YYYY-MM-DD`, empty when unset.
 */
export function dayOf(moment: string | null): string {
  return moment === null ? '' : moment.slice(0, ISO_DATE_LENGTH);
}

/**
 * Total hours of time entries.
 *
 * @param records - Entries.
 * @returns Hours.
 */
export function totalHours(records: readonly LinkedRecord[]): number {
  return records.reduce((sum, record) => sum + record.hours, 0);
}

/** Tasks, time entries or meetings of a person, as rows. */
@Component({
  selector: 'ac-person-links',
  imports: [DatePipe, RouterLink, TagModule],
  template: `
    <section class="ac-panel block">
      @switch (kind()) {
        @case ('tasks') {
          @for (task of tasks(); track task.id) {
            <button
              type="button"
              class="row"
              [class.done]="task.completed !== null"
              (click)="taskOpen.emit(task.id)"
            >
              <i
                [class]="task.completed !== null ? 'pi pi-check-circle' : priority(task).icon"
                [style.color]="task.completed !== null ? null : priority(task).color"
                aria-hidden="true"
              ></i>
              <strong class="grow">{{ task.title }}</strong>
              <span class="ac-muted">{{
                task.completed !== null ? 'Done ' + day(task.completed) : day(task.end_date)
              }}</span>
            </button>
          } @empty {
            <p class="ac-muted">{{ loading() ? 'Loading…' : 'No task with this person.' }}</p>
          }
        }
        @case ('time') {
          @if (records().length > 0) {
            <p class="ac-muted summary">
              {{ hours(records()).toFixed(1) }} h together · {{ records().length }} entries
            </p>
          }
          @for (record of records(); track record.id) {
            <a class="row" routerLink="/time" [queryParams]="{ month: month(record.date) }">
              <i class="pi pi-clock" aria-hidden="true"></i>
              <strong class="grow">{{ record.title }}</strong>
              @if (record.projects.length > 0) {
                <span class="ac-muted">{{ record.projects.join(', ') }}</span>
              }
              <span class="ac-muted">{{ record.hours }} h</span>
              <span class="ac-muted"
                >{{ record.date }}{{ record.start_time ? ' ' + record.start_time : '' }}</span
              >
            </a>
          } @empty {
            <p class="ac-muted">{{ loading() ? 'Loading…' : 'No time entry with this person.' }}</p>
          }
        }
        @case ('meetings') {
          @for (meeting of meetings(); track meeting.id) {
            <a class="row" [routerLink]="['/meetings', meeting.id]">
              <i class="pi pi-microphone" aria-hidden="true"></i>
              <strong class="grow">{{ meeting.title }}</strong>
              @if (look[meeting.status]; as status) {
                <p-tag [value]="status.label" [severity]="status.severity" />
              }
              <span class="ac-muted">{{ meeting.created | date: 'yyyy-MM-dd HH:mm' }}</span>
            </a>
          } @empty {
            <p class="ac-muted">
              {{ loading() ? 'Loading…' : 'Not linked to a speaker of any meeting yet.' }}
            </p>
          }
        }
      }
    </section>
  `,
  styles: `
    .block {
      display: flex;
      flex-direction: column;
      padding: 8px 16px;
    }
    .summary {
      margin: 6px 0;
    }
    .row {
      display: flex;
      gap: 10px;
      align-items: center;
      padding: 8px 0;
      border: none;
      border-bottom: 1px solid var(--ac-panel-border);
      background: none;
      color: inherit;
      font: inherit;
      text-align: left;
      text-decoration: none;
      cursor: pointer;

      &:last-of-type {
        border-bottom: none;
      }
      &:hover strong {
        color: var(--p-primary-color);
      }
      &.done strong {
        color: var(--ac-muted);
        text-decoration: line-through;
      }
    }
    .grow {
      flex: 1;
      min-width: 0;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class PersonLinksComponent {
  /** Items listed. */
  readonly kind = input.required<PersonLinkKind>();
  readonly tasks = input<readonly LinkedTask[]>([]);
  readonly records = input<readonly LinkedRecord[]>([]);
  readonly meetings = input<readonly LinkedMeeting[]>([]);
  readonly loading = input(false);
  /** Task clicked (its id). */
  readonly taskOpen = output<string>();

  protected readonly look: Readonly<Record<string, (typeof STATUS_LOOK)['ready'] | undefined>> =
    STATUS_LOOK;
  protected readonly day = dayOf;
  protected readonly hours = totalHours;
  protected readonly month = (date: string): string => date.slice(0, MONTH_LENGTH);

  /**
   * Priority of a task.
   *
   * @param task - Task.
   * @returns Priority (icon, color).
   */
  protected priority(task: LinkedTask): ReturnType<typeof priorityOf> {
    return priorityOf(task.priority);
  }
}
