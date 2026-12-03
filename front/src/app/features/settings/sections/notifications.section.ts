import { ChangeDetectionStrategy, Component, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ButtonModule } from 'primeng/button';
import { InputNumberModule } from 'primeng/inputnumber';
import { InputTextModule } from 'primeng/inputtext';
import { ToggleSwitchModule } from 'primeng/toggleswitch';
import { NotificationCatalogStore } from '../notification-catalog.store';
import {
  CALENDAR_LEAD_KEY,
  DIGEST_TIME_KEY,
  DISK_THRESHOLD_KEY,
  NOTIFICATIONS_ENABLED_KEY,
  TASK_LEAD_KEY,
} from '../notifications';
import { NotificationEndpointsComponent } from './notification-endpoints.component';
import { NotificationLogDialogComponent } from './notification-log.component';
import { NotificationRoutesComponent } from './notification-routes.component';
import { SettingsSection } from './settings-section';

/** Number setting of the timing rows. */
interface NumberRow {
  readonly key: string;
  readonly label: string;
  readonly hint: string;
  readonly fallback: number;
  readonly min: number;
  readonly max: number;
  readonly suffix: string;
}

/** Longest reminder lead: one week (mirrors the backend limit). */
const MINUTES_PER_WEEK = 10_080;
const MIN_DISK_PERCENT = 50;
const MAX_DISK_PERCENT = 99;
const DEFAULT_DIGEST_TIME = '08:00';
const TIME_PATTERN = /^([01]?\d|2[0-3]):[0-5]\d$/;

const NUMBER_ROWS: readonly NumberRow[] = [
  {
    key: TASK_LEAD_KEY,
    label: 'Task reminder',
    hint: 'Minutes before a task end date for “Task due soon” (0 = no reminder).',
    fallback: 60,
    min: 0,
    max: MINUTES_PER_WEEK,
    suffix: ' min',
  },
  {
    key: CALENDAR_LEAD_KEY,
    label: 'Meeting reminder',
    hint: 'Minutes before an agenda event for “Meeting soon” (calendars linked in Activity → Agenda).',
    fallback: 15,
    min: 0,
    max: MINUTES_PER_WEEK,
    suffix: ' min',
  },
  {
    key: DISK_THRESHOLD_KEY,
    label: 'Disk alert',
    hint: 'Used share of the storage that triggers “Disk almost full”.',
    fallback: 90,
    min: MIN_DISK_PERCENT,
    max: MAX_DISK_PERCENT,
    suffix: ' %',
  },
];

/** Notifications: endpoints, routing, timing; history in a popup. */
@Component({
  selector: 'ac-notifications-section',
  imports: [
    ButtonModule,
    FormsModule,
    InputNumberModule,
    InputTextModule,
    ToggleSwitchModule,
    NotificationEndpointsComponent,
    NotificationLogDialogComponent,
    NotificationRoutesComponent,
  ],
  providers: [NotificationCatalogStore],
  template: `
    <section class="group" id="notifications">
      <div class="heading">
        <h2>Notifications</h2>
        <span class="heading-actions">
          <p-button
            label="History"
            icon="pi pi-history"
            size="small"
            severity="secondary"
            [outlined]="true"
            (onClick)="historyOpen.set(true)"
          />
        </span>
      </div>
      <ac-notification-log-dialog [(visible)]="historyOpen" />
      <p class="ac-muted intro">
        Routes pick events (new mail, deadlines, meetings, failed jobs…) and send them to endpoints:
        the bell of the app, ntfy, Gotify, Discord, Slack, Telegram, email or a webhook. An event no
        route listens to is never sent.
      </p>
      <div class="row">
        <div class="label">
          <strong>Send notifications</strong
          ><small class="ac-muted">Off: no event is sent anywhere.</small>
        </div>
        <p-toggleswitch
          [ngModel]="flag(enabledKey)"
          (ngModelChange)="save(enabledKey, $event, true)"
          ariaLabel="Send notifications"
        />
      </div>
      <div class="subhead">
        <h3>Endpoints</h3>
        <small class="ac-muted">Where messages go.</small>
      </div>
      <ac-notification-endpoints />
      <div class="subhead">
        <h3>Routes</h3>
        <small class="ac-muted"
          >Which events go to which endpoints. Every matching route sends its own message.</small
        >
      </div>
      <ac-notification-routes />
      <div class="subhead">
        <h3>Timing</h3>
      </div>
      @for (row of numberRows; track row.key) {
        <div class="row">
          <div class="label">
            <strong>{{ row.label }}</strong
            ><small class="ac-muted">{{ row.hint }}</small>
          </div>
          <p-inputnumber
            [ngModel]="num(row.key, row.fallback)"
            (ngModelChange)="save(row.key, $event ?? row.fallback)"
            [min]="row.min"
            [max]="row.max"
            [showButtons]="true"
            [suffix]="row.suffix"
            [ariaLabel]="row.label"
          />
        </div>
      }
      <div class="row">
        <div class="label">
          <strong>Morning digest time</strong
          ><small class="ac-muted"
            >Local time (HH:MM) of the daily digest: unread mail, tasks due today, overdue
            tasks.</small
          >
        </div>
        <input
          pInputText
          [ngModel]="text(digestKey, defaultDigest)"
          (ngModelChange)="saveDigest($event)"
          placeholder="08:00"
          aria-label="Morning digest time"
        />
      </div>
    </section>
  `,
  styleUrl: './section.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class NotificationsSectionComponent extends SettingsSection {
  protected readonly enabledKey = NOTIFICATIONS_ENABLED_KEY;
  protected readonly digestKey = DIGEST_TIME_KEY;
  protected readonly defaultDigest = DEFAULT_DIGEST_TIME;
  protected readonly numberRows = NUMBER_ROWS;
  protected readonly historyOpen = signal(false);

  /**
   * Save the digest time once it reads as HH:MM.
   *
   * @param value - Typed time.
   */
  protected saveDigest(value: string): void {
    if (TIME_PATTERN.test(value.trim())) {
      this.save(DIGEST_TIME_KEY, value.trim());
    }
  }
}
