import { inject, Injectable } from '@angular/core';
import type { ManualEntry } from '@domain/contracts';
import { ApiClient, backendUrl } from '../api/api-client';
import { DataSync } from '../state/data-sync.service';

/**
 * URL of one day of manual activity.
 *
 * @param day - Local day "YYYY-MM-DD".
 * @returns Backend URL.
 */
function dayUrl(day: string): string {
  return backendUrl(`/activity/manual/${encodeURIComponent(day)}`);
}

/** What the user wrote they did, one Markdown entry per local day. */
@Injectable({ providedIn: 'root' })
export class ManualActivityApi {
  private readonly api = inject(ApiClient);
  private readonly sync = inject(DataSync);

  /**
   * Entry of a day.
   *
   * @param day - Local day "YYYY-MM-DD".
   * @returns Entry, null when nothing written.
   */
  get(day: string): Promise<ManualEntry | null> {
    return this.api.get<ManualEntry | null>(dayUrl(day));
  }

  /**
   * Store the entry of a day; blank content deletes it.
   *
   * @param day - Local day "YYYY-MM-DD".
   * @param content - Markdown.
   * @param occurredAt - Moment of the entry in the feed.
   * @returns Stored entry, null when deleted.
   */
  async save(day: string, content: string, occurredAt: Date): Promise<ManualEntry | null> {
    const entry = await this.api.put<ManualEntry | null>(
      dayUrl(day),
      { content, occurred_at: occurredAt.toISOString() },
      { silent: true },
    );
    this.sync.invalidate('manual-activity');
    return entry;
  }
}
