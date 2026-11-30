import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  input,
  resource,
  signal,
} from '@angular/core';
import type { MailRuleActivity } from '@domain/contracts';
import { ButtonModule } from 'primeng/button';
import { MailApi } from '../../core/mail/mail.api';
import { NotifyService } from '../../core/notify/notify.service';
import { DataSync } from '../../core/state/data-sync.service';
import { latestValue } from '../../core/state/latest-value';
import { mailDateTime } from './mail-model';

/** Entries shown at first and added by each Load more. */
const PAGE_SIZE = 10;
/** Most entries the server returns at once. */
const MAX_ENTRIES = 200;

/**
 * One-line summary of what a rule did to a mail.
 *
 * @param entry - Activity entry.
 * @returns e.g. "move Archive · forward to a@b.org".
 */
export function activitySummary(entry: MailRuleActivity): string {
  return entry.done.map((done) => `${done.type.replace('_', ' ')} ${done.detail}`).join(' · ');
}

/** History of one folder rule: what it did to each mail, with Undo. */
@Component({
  selector: 'ac-rule-history',
  imports: [ButtonModule],
  template: `
    <ul class="activity">
      @for (entry of entries(); track entry.id) {
        <li [class.undone]="entry.undone_at !== null">
          <time class="ac-muted">{{ mailDateTime(entry.created) }}</time>
          <span class="who">{{ entry.sender_email }}</span>
          <span class="subject">{{ entry.subject || '(no subject)' }}</span>
          <span class="ac-muted done">{{ summary(entry) }}</span>
          @if (entry.undone_at === null) {
            <p-button
              label="Undo"
              icon="pi pi-undo"
              size="small"
              [text]="true"
              (onClick)="undo(entry)"
            />
          } @else {
            <span class="ac-muted">undone</span>
          }
        </li>
      } @empty {
        <li class="ac-muted">
          {{ history.isLoading() ? 'Loading…' : 'This rule has not acted on any mail yet.' }}
        </li>
      }
    </ul>
    @if (hasMore()) {
      <p-button
        label="Load more"
        icon="pi pi-chevron-down"
        size="small"
        [text]="true"
        [loading]="history.isLoading()"
        (onClick)="limit.update((value) => value + pageSize)"
      />
    }
  `,
  styles: `
    .activity {
      display: flex;
      flex-direction: column;
      gap: 4px;
      margin: 0;
      padding: 0;
      list-style: none;
    }
    li {
      display: grid;
      grid-template-columns: auto minmax(0, 160px) minmax(0, 1fr) minmax(0, auto) auto;
      align-items: center;
      gap: 8px;
      font-size: calc(13px * var(--ac-font-scale));
    }
    li.undone {
      opacity: 0.6;
    }
    .who,
    .subject,
    .done {
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    .who {
      font-weight: 500;
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class RuleHistoryComponent {
  private readonly mail = inject(MailApi);
  private readonly notify = inject(NotifyService);
  private readonly sync = inject(DataSync);

  /** Rule whose history is shown. */
  readonly ruleId = input.required<string>();

  protected readonly mailDateTime = mailDateTime;
  protected readonly summary = activitySummary;
  protected readonly pageSize = PAGE_SIZE;
  /** Newest entries shown; Load more adds a page. */
  protected readonly limit = signal(PAGE_SIZE);
  protected readonly history = resource({
    params: () => ({
      ruleId: this.ruleId(),
      limit: this.limit(),
      mail: this.sync.version('mail')(),
      rules: this.sync.version('mail-rules')(),
    }),
    loader: ({ params }) => this.mail.ruleActivity(params.ruleId, params.limit),
  });
  protected readonly entries = latestValue(this.history, []);
  /** A full page came back: older entries may exist (the server caps at 200). */
  protected readonly hasMore = computed(
    () => this.entries().length >= this.limit() && this.limit() < MAX_ENTRIES,
  );

  /**
   * Undo what the rule did to a mail.
   *
   * @param entry - Activity entry.
   */
  protected async undo(entry: MailRuleActivity): Promise<void> {
    const problems = await this.mail.undoRuleActivity(entry.id);
    if (problems.length > 0) {
      this.notify.warn('Partly undone', problems.join(' '));
    } else {
      this.notify.success('Undone');
    }
  }
}
