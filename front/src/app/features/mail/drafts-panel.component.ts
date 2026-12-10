import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  input,
  output,
  signal,
  untracked,
} from '@angular/core';
import type { MailAccount, MailDraft, MailDraftKind } from '@domain/contracts';
import { ButtonModule } from 'primeng/button';
import { TagModule } from 'primeng/tag';
import { TooltipModule } from 'primeng/tooltip';
import { MailApi } from '../../core/mail/mail.api';
import { NotifyService } from '../../core/notify/notify.service';
import { MailDraftsBulkComponent } from './drafts-bulk.component';
import { MailDraftsStore } from './drafts.store';
import { mailTime } from './mail-model';
import { pruned, toggled, withRange } from './mail-selection';
import { bodyPreview } from './outbox-panel.component';

/** Tag shown for replies and forwards (new messages have none). */
const KIND_LABEL: Readonly<Record<MailDraftKind, string | null>> = {
  new: null,
  reply: 'Reply',
  forward: 'Forward',
};

/** Drafts box: saved messages, opened again in the compose dialog or deleted. */
@Component({
  selector: 'ac-mail-drafts',
  imports: [ButtonModule, MailDraftsBulkComponent, TagModule, TooltipModule],
  template: `
    @if (store.items().length === 0) {
      <p class="ac-muted empty">No drafts. Close a message without sending to keep it here.</p>
    } @else {
      <div class="bulk" role="toolbar" aria-label="Draft selection">
        <input
          type="checkbox"
          [checked]="allSelected()"
          [indeterminate]="selected().size > 0 && !allSelected()"
          [attr.aria-label]="allSelected() ? 'Unselect all drafts' : 'Select all drafts'"
          (change)="toggleAll()"
        />
        <span class="ac-muted count">
          {{
            selected().size > 0 ? selected().size + ' selected' : 'Select drafts for group actions'
          }}
        </span>
        @if (selected().size > 0) {
          <span class="bulk-actions">
            <ac-mail-drafts-bulk
              [drafts]="selectedDrafts()"
              [accounts]="accounts()"
              (finished)="clearSelection()"
            />
            <p-button
              icon="pi pi-times"
              size="small"
              severity="secondary"
              [text]="true"
              pTooltip="Clear selection"
              ariaLabel="Clear selection"
              (onClick)="clearSelection()"
            />
          </span>
        }
      </div>
    }
    <ul class="rows">
      @for (item of store.items(); track item.id) {
        <li [class.picked]="selected().has(item.id)">
          <input
            type="checkbox"
            class="pick"
            [checked]="selected().has(item.id)"
            [attr.aria-label]="'Select draft ' + (item.subject || '(no subject)')"
            (click)="onPick($index, $event)"
          />
          <button type="button" class="open" (click)="openDraft.emit(item)">
            <div class="head">
              <span class="to">To: {{ item.to.join(', ') || '(no recipient)' }}</span>
              @if (kindLabel[item.kind]; as label) {
                <p-tag [value]="label" severity="secondary" />
              }
              @if (item.attachments?.length; as count) {
                <span
                  class="files ac-muted"
                  [pTooltip]="fileNames(item)"
                  tooltipPosition="top"
                  [attr.aria-label]="count + ' attachments'"
                >
                  <i class="pi pi-paperclip" aria-hidden="true"></i>{{ count }}
                </span>
              }
              <span class="time ac-muted">{{ mailTime(item.updated) }}</span>
            </div>
            <div class="subject">{{ item.subject || '(no subject)' }}</div>
            <div class="body ac-muted">{{ bodyPreview(item.body) }}</div>
          </button>
          <div class="foot">
            <span class="ac-muted">From {{ accountEmail(item.account_id) }}</span>
            <span class="actions">
              <p-button
                label="Edit"
                icon="pi pi-pencil"
                size="small"
                [outlined]="true"
                (onClick)="openDraft.emit(item)"
              />
              <p-button
                icon="pi pi-trash"
                severity="danger"
                size="small"
                [text]="true"
                pTooltip="Move to Trash"
                ariaLabel="Delete draft"
                (onClick)="remove(item)"
              />
            </span>
          </div>
        </li>
      }
    </ul>
  `,
  styles: `
    :host {
      display: flex;
      flex-direction: column;
      flex: 1;
      min-height: 0;
    }
    .empty {
      margin: 8px 0;
    }
    .bulk {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 8px;
      min-height: 36px;
      margin-bottom: 8px;
      padding: 0 12px;
    }
    .count {
      font-size: calc(13px * var(--ac-font-scale));
    }
    .bulk-actions {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 4px;
      margin-left: auto;
    }
    .pick {
      position: absolute;
      top: 12px;
      left: 12px;
      margin: 0;
    }
    li.picked {
      border-color: var(--p-primary-color);
      background: var(--p-highlight-background, rgb(59 130 246 / 8%));
    }
    .rows {
      display: flex;
      flex-direction: column;
      gap: 8px;
      margin: 0;
      padding: 0;
      min-height: 0;
      overflow-y: auto;
      list-style: none;
    }
    li {
      flex-shrink: 0;
      position: relative;
      display: flex;
      flex-direction: column;
      gap: 4px;
      padding: 10px 12px 10px 36px;
      border: 1px solid var(--ac-panel-border);
      border-radius: 10px;
    }
    .open {
      display: flex;
      flex-direction: column;
      gap: 4px;
      padding: 0;
      border: 0;
      background: none;
      color: inherit;
      font: inherit;
      text-align: left;
      cursor: pointer;
    }
    .head,
    .foot {
      display: flex;
      align-items: center;
      gap: 8px;
      min-width: 0;
    }
    .to {
      flex: 1;
      min-width: 0;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
      font-weight: 500;
    }
    .time,
    .files,
    .foot {
      font-size: calc(12px * var(--ac-font-scale));
    }
    .files {
      display: inline-flex;
      align-items: center;
      gap: 2px;
    }
    .subject {
      font-weight: 600;
    }
    .body {
      font-size: calc(13px * var(--ac-font-scale));
    }
    .actions {
      display: flex;
      gap: 4px;
      margin-left: auto;
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class MailDraftsComponent {
  private readonly mail = inject(MailApi);
  private readonly notify = inject(NotifyService);
  protected readonly store = inject(MailDraftsStore);

  /** Accounts (to show the sending address). */
  readonly accounts = input.required<MailAccount[]>();
  /** Draft to resume in the compose dialog. */
  readonly openDraft = output<MailDraft>();

  /**
   * Names of a draft's attachments (tooltip).
   *
   * @param draft - Draft.
   * @returns Names, one per line.
   */
  protected fileNames(draft: MailDraft): string {
    return (draft.attachments ?? []).map((file) => file.filename).join('\n');
  }

  /** Ids of the drafts picked for a group action. */
  protected readonly selected = signal<ReadonlySet<string>>(new Set());
  /** Position of the last checkbox clicked (shift-click picks the range from it). */
  private lastPicked: number | null = null;
  private readonly ids = computed(() => this.store.items().map((item) => item.id));
  protected readonly allSelected = computed(
    () => this.ids().length > 0 && this.selected().size === this.ids().length,
  );
  /** Picked drafts, in list order. */
  protected readonly selectedDrafts = computed(() =>
    this.store.items().filter((item) => this.selected().has(item.id)),
  );

  /** Drop picked ids of drafts that left the box (sent, deleted). */
  constructor() {
    effect(() => {
      const ids = this.ids();
      untracked(() => {
        this.selected.set(pruned(this.selected(), ids));
      });
    });
  }

  /**
   * Checkbox of a row clicked: flip it, or pick the range from the last one with Shift.
   *
   * @param index - Row position.
   * @param event - Click.
   */
  protected onPick(index: number, event: MouseEvent): void {
    const id = this.ids()[index];
    if (id === undefined) {
      return;
    }
    const range = event.shiftKey && this.lastPicked !== null;
    this.selected.set(
      range
        ? withRange(this.selected(), this.ids(), this.lastPicked ?? index, index)
        : toggled(this.selected(), id),
    );
    (event.target as HTMLInputElement).checked = this.selected().has(id);
    this.lastPicked = index;
  }

  /** Pick every draft, or none when all are picked. */
  protected toggleAll(): void {
    this.selected.set(this.allSelected() ? new Set() : new Set(this.ids()));
  }

  /** Unpick every draft. */
  protected clearSelection(): void {
    this.selected.set(new Set());
    this.lastPicked = null;
  }

  protected readonly kindLabel = KIND_LABEL;
  protected readonly mailTime = mailTime;
  protected readonly bodyPreview = bodyPreview;
  private readonly emails = computed(
    () => new Map(this.accounts().map((account) => [account.id, account.email])),
  );

  /**
   * Address of an account.
   *
   * @param accountId - Account id.
   * @returns Email, empty when unknown.
   */
  protected accountEmail(accountId: string): string {
    return this.emails().get(accountId) ?? '';
  }

  /**
   * Move a draft to the Trash (restorable from there).
   *
   * @param item - Draft.
   */
  protected async remove(item: MailDraft): Promise<void> {
    await this.mail.deleteDraft(item.id);
    this.notify.info('Draft moved to Trash', item.subject || '(no subject)');
  }
}
