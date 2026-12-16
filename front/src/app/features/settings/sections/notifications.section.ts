import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ButtonModule } from 'primeng/button';
import { InputNumberModule } from 'primeng/inputnumber';
import { ChipModule } from 'primeng/chip';
import { InputTextModule } from 'primeng/inputtext';
import { TextareaModule } from 'primeng/textarea';
import { ToggleSwitchModule } from 'primeng/toggleswitch';
import { TooltipModule } from 'primeng/tooltip';
import { NotificationsApi } from '../../../core/notifications/notifications.api';
import { NotifyService } from '../../../core/notify/notify.service';
import { DEFAULT_DIGEST_PARTS, partLabel } from '../digest-parts';
import { NotificationCatalogStore } from '../notification-catalog.store';
import {
  CALENDAR_LEAD_KEY,
  DIGEST_AI_INSTRUCTION_KEY,
  DIGEST_AI_KEY,
  DIGEST_SECTIONS_KEY,
  DIGEST_TIME_KEY,
  DISK_THRESHOLD_KEY,
  MAX_DIGEST_INSTRUCTION_CHARS,
  NOTIFICATIONS_ENABLED_KEY,
  TASK_LEAD_KEY,
} from '../notifications';
import { DigestPartPickerComponent } from './digest-part-picker.component';
import { NotificationEndpointsComponent } from './notification-endpoints.component';
import { NotificationLogDialogComponent } from './notification-log.component';
import { NotificationRoutesComponent } from './notification-routes.component';
import { WebPushDeviceComponent } from './web-push-device.component';
import { AiRoutingComponent } from './ai-routing.component';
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
    AiRoutingComponent,
    ButtonModule,
    ChipModule,
    FormsModule,
    DigestPartPickerComponent,
    InputNumberModule,
    InputTextModule,
    TextareaModule,
    ToggleSwitchModule,
    TooltipModule,
    NotificationEndpointsComponent,
    NotificationLogDialogComponent,
    NotificationRoutesComponent,
    WebPushDeviceComponent,
  ],
  providers: [NotificationCatalogStore],
  template: `
    <section
      class="group"
      id="notifications"
      data-keywords="alerts push endpoints routes ntfy webhook telegram discord gotify email reminders digest morning briefing timing history"
    >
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
      <ac-ai-routing [tasks]="['notification_digest']" />
      <ac-notification-log-dialog [(visible)]="historyOpen" />
      <p class="ac-muted intro">
        Routes pick events (new mail, deadlines, meetings, failed jobs…) and send them to endpoints:
        the bell of the app, web push to your devices, ntfy, Gotify, Discord, Slack, Telegram, email or a webhook. An event no
        route listens to is never sent.
      </p>
      <div class="row" data-keywords="enable disable mute silence">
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
      <ac-web-push-device />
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
      <div class="subhead">
        <h3>Morning digest</h3>
        <small class="ac-muted">One message a day with the parts picked below.</small>
      </div>
      <div class="row" data-keywords="morning hour schedule daily">
        <div class="label">
          <strong>Digest time</strong
          ><small class="ac-muted">Local time (HH:MM) the digest is sent each day.</small>
        </div>
        <span class="digest-actions">
          <input
            pInputText
            [ngModel]="text(digestKey, defaultDigest)"
            (ngModelChange)="saveDigest($event)"
            placeholder="08:00"
            aria-label="Morning digest time"
          />
          <p-button
            label="Send now"
            icon="pi pi-send"
            size="small"
            severity="secondary"
            [outlined]="true"
            [loading]="sendingDigest()"
            (onClick)="sendDigest()"
            pTooltip="Send today's digest again, through the routes listening to “Morning digest”"
          />
        </span>
      </div>
      <div class="row stacked">
        <div class="label">
          <strong>Content</strong
          ><small class="ac-muted">Parts of the digest, shown in this order.</small>
        </div>
        <div class="digest-parts">
          <p-button
            label="Choose parts"
            icon="pi pi-th-large"
            size="small"
            severity="secondary"
            [outlined]="true"
            (onClick)="partPickerOpen.set(true)"
          />
          @for (part of digestSections(); track part) {
            <p-chip [label]="partLabel(part)" />
          } @empty {
            <small class="ac-muted">No part picked: the digest says so.</small>
          }
        </div>
      </div>
      <ac-digest-part-picker
        [(visible)]="partPickerOpen"
        [selection]="digestSections()"
        (selectionChange)="save(digestSectionsKey, [...$event], true)"
      />
      <div class="row" data-keywords="llm rewrite briefing">
        <div class="label">
          <strong>Smart digest (AI)</strong
          ><small class="ac-muted"
            >The AI rewrites the digest into a short prioritized briefing. Model: AI routing above →
            Morning digest (Assistant until set). The plain digest is sent if the AI fails.</small
          >
        </div>
        <p-toggleswitch
          [ngModel]="flag(digestAiKey)"
          (ngModelChange)="save(digestAiKey, $event, true)"
          ariaLabel="Smart digest (AI)"
        />
      </div>
      @if (flag(digestAiKey)) {
        <div class="row stacked">
          <div class="label">
            <strong>AI instruction</strong
            ><small class="ac-muted"
              >Your own guidance for the rewrite: tone, language, what to put first or leave out
              (e.g. “Answer in French, start with my meetings, skip newsletters”).</small
            >
          </div>
          <textarea
            pTextarea
            [rows]="3"
            [autoResize]="true"
            [maxlength]="maxInstruction"
            [ngModel]="text(digestInstructionKey)"
            (ngModelChange)="save(digestInstructionKey, $event)"
            placeholder="No extra instruction"
            aria-label="AI instruction for the morning digest"
          ></textarea>
        </div>
      }
    </section>
  `,
  styleUrl: './section.scss',
  styles: `
    .digest-actions,
    .digest-parts {
      display: inline-flex;
      align-items: center;
      gap: 8px;
    }
    .digest-parts {
      flex-wrap: wrap;
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class NotificationsSectionComponent extends SettingsSection {
  protected readonly enabledKey = NOTIFICATIONS_ENABLED_KEY;
  protected readonly digestKey = DIGEST_TIME_KEY;
  protected readonly defaultDigest = DEFAULT_DIGEST_TIME;
  protected readonly digestSectionsKey = DIGEST_SECTIONS_KEY;
  protected readonly digestAiKey = DIGEST_AI_KEY;
  protected readonly digestInstructionKey = DIGEST_AI_INSTRUCTION_KEY;
  protected readonly maxInstruction = MAX_DIGEST_INSTRUCTION_CHARS;
  protected readonly partLabel = partLabel;
  protected readonly partPickerOpen = signal(false);
  protected readonly numberRows = NUMBER_ROWS;
  protected readonly historyOpen = signal(false);
  /** Digest resend in progress. */
  protected readonly sendingDigest = signal(false);
  private readonly notificationsApi = inject(NotificationsApi);
  private readonly notify = inject(NotifyService);

  /**
   * Picked digest parts.
   *
   * @returns Part keys (stable reference while unchanged).
   */
  protected digestSections(): readonly string[] {
    return this.stableList(DIGEST_SECTIONS_KEY, DEFAULT_DIGEST_PARTS);
  }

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

  /** Send the morning digest of today now (errors are toasted by the API client). */
  protected async sendDigest(): Promise<void> {
    if (this.sendingDigest()) {
      return;
    }
    this.sendingDigest.set(true);
    try {
      const sent = await this.notificationsApi.sendDigest();
      if (sent.ai_error) {
        this.notify.warn('Plain digest sent: the AI failed', sent.ai_error);
      } else {
        this.notify.success('Morning digest sent');
      }
    } catch {
      // Already shown as a toast.
    } finally {
      this.sendingDigest.set(false);
    }
  }
}
