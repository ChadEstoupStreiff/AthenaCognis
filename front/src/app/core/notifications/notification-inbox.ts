import { computed, DestroyRef, inject, Injectable, signal } from '@angular/core';
import type { NotificationInboxItem } from '@domain/contracts';
import { NotifyService } from '../notify/notify.service';
import { NotificationsApi } from './notifications.api';

/** Bell messages are written by the backend at any time: re-read this often. */
const INBOX_REFRESH_MS = 30_000;
/** Largest count shown as is; above it the badge reads `99+`. */
export const INBOX_BADGE_MAX = 99;
/** At most this many toasts per refresh (a burst shows in the bell, not on screen). */
const MAX_TOASTS = 3;

/**
 * Messages newer than the last one seen, oldest first, worth a toast.
 *
 * @param items - Messages, newest first.
 * @param lastSeenId - Newest id already known (null on the first load: no toast).
 * @returns Unread normal or high priority messages to show.
 */
export function toastWorthy(
  items: readonly NotificationInboxItem[],
  lastSeenId: number | null,
): NotificationInboxItem[] {
  if (lastSeenId === null) {
    return [];
  }
  return items
    .filter((item) => item.id > lastSeenId && !item.is_read && item.priority !== 'low')
    .slice(0, MAX_TOASTS)
    .reverse();
}

/**
 * Text of the bell badge.
 *
 * @param count - Unread messages.
 * @returns `null` when nothing is unread, the count, or `99+`.
 */
export function inboxBadge(count: number): string | null {
  if (count <= 0) {
    return null;
  }
  return count > INBOX_BADGE_MAX ? `${String(INBOX_BADGE_MAX)}+` : String(count);
}

/** In-app bell: messages routed to the "In-app" endpoint, polled while the app is open. */
@Injectable({ providedIn: 'root' })
export class NotificationInbox {
  private readonly api = inject(NotificationsApi);
  private readonly notify = inject(NotifyService);
  private lastSeenId: number | null = null;

  readonly items = signal<readonly NotificationInboxItem[]>([]);
  readonly unread = signal(0);
  readonly badge = computed(() => inboxBadge(this.unread()));

  /** Load now, then poll. */
  constructor() {
    void this.refresh();
    const timer = setInterval(() => {
      void this.refresh();
    }, INBOX_REFRESH_MS);
    inject(DestroyRef).onDestroy(() => {
      clearInterval(timer);
    });
  }

  /** Re-read the messages, toasting the new ones. */
  async refresh(): Promise<void> {
    try {
      const page = await this.api.inbox();
      this.showToasts(toastWorthy(page.items, this.lastSeenId));
      this.lastSeenId = page.items[0]?.id ?? this.lastSeenId ?? 0;
      this.items.set(page.items);
      this.unread.set(page.unread);
    } catch {
      // Backend unreachable: keep the last messages, the next poll retries.
    }
  }

  /**
   * Mark messages read.
   *
   * @param ids - Messages, undefined for all.
   */
  async markRead(ids?: readonly number[]): Promise<void> {
    await this.api.markRead(ids);
    await this.refresh();
  }

  /** Delete every message. */
  async clear(): Promise<void> {
    await this.api.clearInbox();
    await this.refresh();
  }

  /**
   * Toast new messages (high priority as warnings).
   *
   * @param items - Messages, oldest first.
   */
  private showToasts(items: readonly NotificationInboxItem[]): void {
    for (const item of items) {
      if (item.priority === 'high') {
        this.notify.warn(item.title, item.body);
      } else {
        this.notify.info(item.title, item.body);
      }
    }
  }
}
