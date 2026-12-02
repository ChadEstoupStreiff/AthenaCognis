import { DestroyRef, inject, Injectable, signal } from '@angular/core';
import type { ChatPendingCall, ChatRunState, ChatToolCall } from '@domain/contracts';
import { parseToolCalls } from '@domain/mappers';
import { ChatApi } from './chat.api';

const POLL_MS = 400;
/** Polls to wait for a just-sent message to start generating. */
const START_GRACE_POLLS = 8;

/** Live partial answer of a session (the backend exposes it by polling, not streaming). */
@Injectable()
export class ChatStream {
  private readonly chat = inject(ChatApi);
  private timer: ReturnType<typeof setTimeout> | null = null;
  private sessionId: string | null = null;
  private grace = 0;
  private titling = false;

  /** Whether an answer is being generated. */
  readonly running = signal(false);
  /** Partial answer so far. */
  readonly partial = signal('');
  /** Tool calls finished so far. */
  readonly tools = signal<readonly ChatToolCall[]>([]);
  /** Tool calls waiting for approval. */
  readonly pending = signal<readonly ChatPendingCall[]>([]);

  /** Stop polling on destroy. */
  constructor() {
    inject(DestroyRef).onDestroy(() => {
      this.stop();
    });
  }

  /**
   * Follow a session until its generation ends.
   *
   * @param sessionId - Session id.
   * @param onDone - Called once the answer is saved, and again once the AI has (re)named the conversation.
   * @param justSent - A message was just sent: wait a little for the generation to start.
   */
  follow(sessionId: string, onDone: () => void, justSent = false): void {
    this.stop();
    this.sessionId = sessionId;
    this.grace = justSent ? START_GRACE_POLLS : 0;
    this.titling = false;
    // A just-sent message is being answered: show it at once, not after the first poll.
    this.running.set(justSent);
    void this.poll(sessionId, onDone);
  }

  /** Stop following. */
  stop(): void {
    if (this.timer !== null) {
      clearTimeout(this.timer);
      this.timer = null;
    }
    this.sessionId = null;
    this.titling = false;
    this.running.set(false);
    this.partial.set('');
    this.tools.set([]);
    this.pending.set([]);
  }

  /**
   * Poll once and schedule the next poll while running.
   *
   * @param sessionId - Session id.
   * @param onDone - Completion callback.
   */
  private async poll(sessionId: string, onDone: () => void): Promise<void> {
    try {
      const state = await this.chat.runState(sessionId);
      if (this.sessionId !== sessionId) {
        return;
      }
      if (state.state === 'running' || this.grace > 0) {
        this.showProgress(state);
        this.timer = setTimeout(() => void this.poll(sessionId, onDone), POLL_MS);
        return;
      }
      if (state.state === 'titling') {
        this.awaitTitle(sessionId, onDone);
        return;
      }
    } catch {
      // Backend restarted: treat as finished.
    }
    const changed = this.running() || this.titling;
    this.stop();
    if (changed) {
      onDone();
    }
  }

  /**
   * Show the answer so far (or keep waiting for a just-sent message to start).
   *
   * @param state - Polled state.
   */
  private showProgress(state: ChatRunState): void {
    this.grace = state.state === 'running' ? 0 : this.grace - 1;
    this.running.set(true);
    this.partial.set(state.answer ?? '');
    this.tools.set(parseToolCalls(state.tools));
    this.pending.set(state.pending ?? []);
  }

  /**
   * Answer saved, title pending: show the answer now, keep polling quietly for the title.
   *
   * @param sessionId - Session id.
   * @param onDone - Completion callback.
   */
  private awaitTitle(sessionId: string, onDone: () => void): void {
    if (this.running()) {
      this.running.set(false);
      this.partial.set('');
      this.tools.set([]);
      this.pending.set([]);
      onDone();
    }
    this.titling = true;
    this.timer = setTimeout(() => void this.poll(sessionId, onDone), POLL_MS);
  }
}
