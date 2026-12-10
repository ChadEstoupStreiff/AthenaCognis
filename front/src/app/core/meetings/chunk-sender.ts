import { HttpErrorResponse } from '@angular/common/http';
import { inject, Injectable, signal } from '@angular/core';
import { ChunkStore, type StoredChunk } from './chunk-store';
import { MeetingsApi } from './meetings.api';
import { RecordingState } from './recording-state';
import { chunkFailure, retryDelay } from './send-policy';

const IDLE_CHECK_MS = 5000;
const SENT_POLL_MS = 300;

/**
 * Wait some time.
 *
 * @param milliseconds - Delay.
 * @returns Resolves after the delay.
 */
function sleep(milliseconds: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, milliseconds));
}

/**
 * HTTP status of a failed request.
 *
 * @param error - Thrown value.
 * @returns Status, 0 without response.
 */
function statusOf(error: unknown): number {
  return error instanceof HttpErrorResponse ? error.status : 0;
}

/**
 * Sends saved audio chunks in order until the server confirms each one.
 *
 * Chunks are saved in IndexedDB before sending and deleted only once acknowledged, so a closed
 * tab, a crash or a network cut loses nothing: the loop resumes at the next visit. Resending a
 * chunk is harmless (the server keys chunks by number).
 */
@Injectable({ providedIn: 'root' })
export class ChunkSender {
  private readonly store = inject(ChunkStore);
  private readonly api = inject(MeetingsApi);
  private started = false;
  private wake: (() => void) | null = null;

  /** Chunks saved in the browser and not confirmed yet. */
  readonly unsent = inject(RecordingState).unsent;
  /** Failures in a row (0 while sending works). */
  readonly failures = signal(0);
  /** Set when the browser cannot store audio (IndexedDB missing or full). */
  readonly storageError = signal<string | null>(null);

  /** Start the send loop once (app start: picks up audio left by a previous visit). */
  start(): void {
    if (this.started || typeof indexedDB === 'undefined') {
      return;
    }
    this.started = true;
    void this.loop();
  }

  /**
   * Save a chunk durably, then queue it for sending.
   *
   * @param chunk - Chunk.
   */
  async enqueue(chunk: StoredChunk): Promise<void> {
    try {
      await this.store.put(chunk);
      this.storageError.set(null);
    } catch (error) {
      this.storageError.set(error instanceof Error ? error.message : 'Cannot save audio.');
      throw error;
    }
    this.unsent.update((count) => count + 1);
    this.start();
    this.wake?.();
  }

  /**
   * Wait until every chunk of a meeting reached the server.
   *
   * @param meetingId - Meeting id.
   */
  async waitUntilSent(meetingId: string): Promise<void> {
    this.wake?.();
    while ((await this.store.pending()).has(meetingId)) {
      await sleep(SENT_POLL_MS);
    }
  }

  /**
   * Highest chunk number saved in the browser for a meeting.
   *
   * @param meetingId - Meeting id.
   * @returns Number, -1 when none is waiting.
   */
  async highestUnsent(meetingId: string): Promise<number> {
    return (await this.store.pending()).get(meetingId) ?? -1;
  }

  /**
   * Forget the chunks of a deleted meeting.
   *
   * @param meetingId - Meeting id.
   */
  async discard(meetingId: string): Promise<void> {
    await this.store.deleteMeeting(meetingId);
    this.unsent.set(await this.store.count());
  }

  /** Send forever: oldest chunk first, retry with backoff, sleep when empty. */
  private async loop(): Promise<void> {
    this.unsent.set(await this.store.count());
    for (;;) {
      const chunk = await this.store.oldest();
      if (chunk === null) {
        await this.idle();
        continue;
      }
      await this.sendOne(chunk);
    }
  }

  /**
   * Send one chunk and apply the outcome.
   *
   * @param chunk - Chunk.
   */
  private async sendOne(chunk: StoredChunk): Promise<void> {
    try {
      await this.api.sendChunk(chunk.meetingId, chunk.sequence, chunk.data);
      await this.store.delete(chunk.meetingId, chunk.sequence);
      this.failures.set(0);
    } catch (error) {
      await this.handleFailure(chunk, statusOf(error));
    }
    this.unsent.set(await this.store.count());
  }

  /**
   * Retry later, or drop what can never be accepted.
   *
   * @param chunk - Failed chunk.
   * @param status - HTTP status.
   */
  private async handleFailure(chunk: StoredChunk, status: number): Promise<void> {
    const action = chunkFailure(status);
    if (action === 'drop-meeting') {
      await this.store.deleteMeeting(chunk.meetingId);
      return;
    }
    if (action === 'drop-chunk') {
      await this.store.delete(chunk.meetingId, chunk.sequence);
      return;
    }
    this.failures.update((count) => count + 1);
    await this.idle(retryDelay(this.failures()));
  }

  /**
   * Wait for a new chunk, a retry delay, or the periodic check.
   *
   * @param milliseconds - Longest wait.
   */
  private idle(milliseconds = IDLE_CHECK_MS): Promise<void> {
    return new Promise((resolve) => {
      const done = (): void => {
        clearTimeout(timer);
        window.removeEventListener('online', done);
        this.wake = null;
        resolve();
      };
      const timer = setTimeout(done, milliseconds);
      this.wake = done;
      window.addEventListener('online', done);
    });
  }
}
