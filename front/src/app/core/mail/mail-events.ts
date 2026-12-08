import { DestroyRef, inject, Injectable, InjectionToken, signal } from '@angular/core';
import { backendUrl } from '../api/api-client';
import { DataSync } from '../state/data-sync.service';

/** Server-Sent Events stream of stored mail changes (new mail synced, rules applied). */
export const MAIL_EVENTS_PATH = '/mail/events';
/** Event name the backend sends on each change. */
export const MAIL_EVENT = 'mail';
/** Wait before reopening a stream the browser gave up on (401, backend down at start). */
export const MAIL_EVENTS_REOPEN_MS = 15_000;
/** `EventSource.CLOSED`: the browser gave up reconnecting. */
const EVENT_SOURCE_CLOSED = 2;

/** Opens an event stream (replaced in tests). */
export type EventSourceFactory = (url: string) => EventSource;

/** Event stream factory, `new EventSource` by default. */
export const MAIL_EVENT_SOURCE = new InjectionToken<EventSourceFactory>('MAIL_EVENT_SOURCE', {
  providedIn: 'root',
  factory: () => (url: string) => new EventSource(url),
});

/** Live mail changes pushed by the backend: refreshes every mail view as soon as mail lands. */
@Injectable({ providedIn: 'root' })
export class MailEvents {
  private readonly sync = inject(DataSync);
  private readonly openSource = inject(MAIL_EVENT_SOURCE);
  private source: EventSource | null = null;
  private reopenTimer: ReturnType<typeof setTimeout> | null = null;
  private hasOpened = false;

  /** True while the stream is open (polling fallbacks pause meanwhile). */
  readonly connected = signal(false);

  /** Open the stream for the app lifetime. */
  constructor() {
    this.open();
    inject(DestroyRef).onDestroy(() => {
      this.close();
    });
  }

  /** Open a new stream; the browser reconnects it by itself after network drops. */
  private open(): void {
    const source = this.openSource(backendUrl(MAIL_EVENTS_PATH));
    this.source = source;
    source.addEventListener(MAIL_EVENT, () => {
      this.sync.invalidate('mail');
    });
    source.addEventListener('open', () => {
      this.onOpen();
    });
    source.addEventListener('error', () => {
      this.onError(source);
    });
  }

  /** Mark the stream live; after a reconnect, re-read the mail missed meanwhile. */
  private onOpen(): void {
    if (this.hasOpened) {
      this.sync.invalidate('mail');
    }
    this.hasOpened = true;
    this.connected.set(true);
  }

  /**
   * Mark the stream down; reopen it later when the browser stopped retrying.
   *
   * @param source - Failed stream.
   */
  private onError(source: EventSource): void {
    this.connected.set(false);
    if (source.readyState !== EVENT_SOURCE_CLOSED || this.reopenTimer !== null) {
      return;
    }
    this.reopenTimer = setTimeout(() => {
      this.reopenTimer = null;
      this.open();
    }, MAIL_EVENTS_REOPEN_MS);
  }

  /** Close the stream and cancel a pending reopen. */
  private close(): void {
    this.source?.close();
    this.source = null;
    if (this.reopenTimer !== null) {
      clearTimeout(this.reopenTimer);
      this.reopenTimer = null;
    }
  }
}
