import { inject, Injectable } from '@angular/core';
import type {
  ActivityItem,
  ChatSession,
  DataSourceInfo,
  DayStatus,
  MailAccount,
  MailSummary,
  MailView,
} from '@domain/contracts';
import { ApiClient, backendUrl, type RequestOptions } from '../api/api-client';

const AGENDA_SOURCE = 'agenda';
const MAIL_VIEW: MailView = 'priority';
const MAIL_FETCH_LIMIT = 40;

/** Mail block of Home. */
export interface MailOverview {
  readonly unread: Partial<Record<MailView, number>>;
  readonly messages: readonly MailSummary[];
}

/**
 * Run a request, answering null on failure (one broken source never breaks Home).
 *
 * @param request - Request.
 * @returns Its value, or null.
 */
async function optional<T>(request: Promise<T>): Promise<T | null> {
  try {
    return await request;
  } catch {
    return null;
  }
}

/** Cross-feature data of Home: agenda, mail, activity generation, chats. All requests are silent. */
@Injectable({ providedIn: 'root' })
export class HomeFeedApi {
  private readonly api = inject(ApiClient);

  /**
   * Agenda events of a window.
   *
   * @param start - Window start.
   * @param end - Window end (excluded).
   * @param signal - Abort signal.
   * @returns Events, null when the Agenda source is not set up or unreachable.
   */
  async agenda(start: Date, end: Date, signal: AbortSignal): Promise<ActivityItem[] | null> {
    const options = this.options(signal);
    const sources = await optional(
      this.api.get<DataSourceInfo[]>(backendUrl('/activity/sources'), options),
    );
    const agenda = sources?.find((source) => source.key === AGENDA_SOURCE);
    if (agenda?.state !== 'active') {
      return null;
    }
    return optional(
      this.api.get<ActivityItem[]>(backendUrl(`/activity/sources/${AGENDA_SOURCE}/feed`), {
        ...options,
        params: { start: start.toISOString(), end: end.toISOString() },
      }),
    );
  }

  /**
   * Unread counts and the priority view.
   *
   * @param signal - Abort signal.
   * @returns Overview, null without a mail account.
   */
  async mail(signal: AbortSignal): Promise<MailOverview | null> {
    const options = this.options(signal);
    const accounts = await optional(
      this.api.get<MailAccount[]>(backendUrl('/mail/accounts'), options),
    );
    if (accounts === null || accounts.length === 0) {
      return null;
    }
    const [unread, messages] = await Promise.all([
      optional(
        this.api.get<Partial<Record<MailView, number>>>(backendUrl('/mail/counts'), options),
      ),
      optional(
        this.api.get<MailSummary[]>(backendUrl('/mail/messages'), {
          ...options,
          params: { view: MAIL_VIEW, limit: MAIL_FETCH_LIMIT },
        }),
      ),
    ]);
    return { unread: unread ?? {}, messages: messages ?? [] };
  }

  /**
   * Activity generation status of a span.
   *
   * @param first - First local day.
   * @param last - Last local day.
   * @param signal - Abort signal.
   * @returns Statuses, null when unavailable.
   */
  dayStatus(first: string, last: string, signal: AbortSignal): Promise<DayStatus[] | null> {
    return optional(
      this.api.get<DayStatus[]>(backendUrl('/activity-generation/daily-status'), {
        ...this.options(signal),
        params: { first, last },
      }),
    );
  }

  /**
   * Assistant conversations, newest first.
   *
   * @param signal - Abort signal.
   * @returns Sessions, empty when unavailable.
   */
  async chats(signal: AbortSignal): Promise<ChatSession[]> {
    return (
      (await optional(
        this.api.get<ChatSession[]>(backendUrl('/chat/list'), this.options(signal)),
      )) ?? []
    );
  }

  /**
   * Silent request options.
   *
   * @param signal - Abort signal.
   * @returns Options.
   */
  private options(signal: AbortSignal): RequestOptions {
    return { silent: true, signal };
  }
}
