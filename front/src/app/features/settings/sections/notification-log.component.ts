import { DatePipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  effect,
  inject,
  model,
  signal,
  untracked,
} from '@angular/core';
import type { NotificationLogEntry } from '@domain/contracts';
import { ButtonModule } from 'primeng/button';
import { DialogModule } from 'primeng/dialog';
import { PaginatorModule, type PaginatorState } from 'primeng/paginator';
import { TagModule } from 'primeng/tag';
import { NotificationsApi } from '../../../core/notifications/notifications.api';
import { NotifyService } from '../../../core/notify/notify.service';

/** Rows shown per page by default. */
const DEFAULT_PAGE_SIZE = 25;
const MEDIUM_PAGE_SIZE = 50;
const LARGE_PAGE_SIZE = 100;
const PAGE_SIZES = [DEFAULT_PAGE_SIZE, MEDIUM_PAGE_SIZE, LARGE_PAGE_SIZE];

/** Popup of the notification history, page by page, with each delivery's error. */
@Component({
  selector: 'ac-notification-log-dialog',
  imports: [DatePipe, ButtonModule, DialogModule, PaginatorModule, TagModule],
  template: `
    <p-dialog
      header="Notification history"
      [modal]="true"
      [(visible)]="visible"
      [style]="{ width: 'min(900px, 96vw)', height: '86vh' }"
      [contentStyle]="{ flex: '1 1 auto', display: 'flex', flexDirection: 'column' }"
      [maximizable]="true"
      [dismissableMask]="true"
    >
      <div class="row">
        <small class="ac-muted">{{
          total() === 0 ? 'Nothing sent yet.' : total() + ' deliveries'
        }}</small>
        <div class="inline">
          <p-button
            label="Refresh"
            icon="pi pi-refresh"
            size="small"
            severity="secondary"
            [outlined]="true"
            [loading]="loading()"
            (onClick)="load()"
          />
          <p-button
            label="Clear"
            size="small"
            severity="danger"
            [outlined]="true"
            [disabled]="total() === 0"
            (onClick)="clear()"
          />
        </div>
      </div>
      <div class="entries">
        @if (entries().length > 0) {
          <table class="collected">
            @for (entry of entries(); track entry.id) {
              <tr>
                <td>{{ entry.created + 'Z' | date: 'short' }}</td>
                <td>
                  @if (entry.delivered) {
                    <p-tag severity="success" value="Sent" />
                  } @else {
                    <p-tag severity="danger" value="Failed" />
                  }
                </td>
                <td>
                  <strong>{{ entry.title }}</strong
                  ><br /><small class="ac-muted"
                    >{{ entry.event }} · {{ entry.route }} → {{ entry.endpoint }}</small
                  >
                  @if (entry.error) {
                    <br /><small class="ac-muted">{{ entry.error }}</small>
                  }
                </td>
              </tr>
            }
          </table>
        }
      </div>
      @if (total() > pageSize()) {
        <p-paginator
          [first]="first()"
          [rows]="pageSize()"
          [totalRecords]="total()"
          [rowsPerPageOptions]="pageSizes"
          (onPageChange)="changePage($event)"
        />
      }
    </p-dialog>
  `,
  styleUrl: './section.scss',
  styles: '.entries { flex: 1 1 auto; overflow: auto; }',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class NotificationLogDialogComponent {
  private readonly api = inject(NotificationsApi);
  private readonly notify = inject(NotifyService);
  readonly visible = model(false);
  protected readonly pageSizes = PAGE_SIZES;
  protected readonly entries = signal<readonly NotificationLogEntry[]>([]);
  protected readonly total = signal(0);
  protected readonly first = signal(0);
  protected readonly pageSize = signal(DEFAULT_PAGE_SIZE);
  protected readonly loading = signal(false);

  /** Load the first page each time the popup opens. */
  constructor() {
    effect(() => {
      if (this.visible()) {
        untracked(() => {
          this.first.set(0);
          void this.load();
        });
      }
    });
  }

  /** Fetch the current page. */
  protected async load(): Promise<void> {
    this.loading.set(true);
    try {
      const page = await this.api.log(this.first(), this.pageSize());
      this.entries.set(page.items);
      this.total.set(page.total);
    } finally {
      this.loading.set(false);
    }
  }

  /**
   * Show another page.
   *
   * @param state - Paginator position.
   */
  protected changePage(state: PaginatorState): void {
    this.first.set(state.first ?? 0);
    this.pageSize.set(state.rows ?? DEFAULT_PAGE_SIZE);
    void this.load();
  }

  /** Delete every delivery. */
  protected async clear(): Promise<void> {
    try {
      await this.api.clearLog();
      this.entries.set([]);
      this.total.set(0);
      this.first.set(0);
    } catch {
      this.notify.error('Could not clear the notification log.');
    }
  }
}
