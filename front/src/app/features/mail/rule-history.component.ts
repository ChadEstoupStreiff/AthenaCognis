import { ChangeDetectionStrategy, Component, inject, input, resource } from '@angular/core';
import type { MailRuleActivity } from '@domain/contracts';
import { ButtonModule } from 'primeng/button';
import { MailApi } from '../../core/mail/mail.api';
import { NotifyService } from '../../core/notify/notify.service';
import { DataSync } from '../../core/state/data-sync.service';
import { latestValue } from '../../core/state/latest-value';
import { mailDateTime } from './mail-model';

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
  protected readonly history = resource({
    params: () => ({
      ruleId: this.ruleId(),
      mail: this.sync.version('mail')(),
      rules: this.sync.version('mail-rules')(),
    }),
    loader: ({ params }) => this.mail.ruleActivity(params.ruleId),
  });
  protected readonly entries = latestValue(this.history, []);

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
