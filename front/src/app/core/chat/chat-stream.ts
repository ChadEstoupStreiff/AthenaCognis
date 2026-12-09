import { DestroyRef, inject, Injectable, InjectionToken, signal } from '@angular/core';
import type { ChatPendingCall, ChatPlanStep, ChatRunState, ChatToolCall } from '@domain/contracts';
import { parseToolCalls } from '@domain/mappers';
import { ChatApi } from './chat.api';

const POLL_MS = 400;
/** Polls to wait for a just-sent message to start generating. */
const START_GRACE_POLLS = 8;

/** Opens a server-sent event stream; `null` when the browser has none (then the state is polled). */
export type EventSourceFactory = (url: string) => EventSource | null;

/** How live answer states are received (replaced in tests). */
export const EVENT_SOURCE_FACTORY = new InjectionToken<EventSourceFactory>('EVENT_SOURCE_FACTORY', {
  providedIn: 'root',
  factory: () => (url: string) =>
    typeof EventSource === 'undefined' ? null : new EventSource(url),
});

/**
 * Live partial answer of a session: pushed by the backend as server-sent events, polled when the
 * stream cannot be opened or breaks.
 */
@Injectable()
export class ChatStream {
  private readonly chat = inject(ChatApi);
  private readonly openEvents = inject(EVENT_SOURCE_FACTORY);
  private timer: ReturnType<typeof setTimeout> | null = null;
  private source: EventSource | null = null;
  private sessionId: string | null = null;
  private onDone: () => void = () => undefined;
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
  /** Model round running now (1-based), 0 when unknown. */
  readonly round = signal(0);
  /** Most model rounds allowed, 0 when unknown or unlimited. */
  readonly maxRounds = signal(0);
  /** The model is reviewing its answer before giving it. */
  readonly checking = signal(false);
  /** Plan of a plan-mode answer so far. */
  readonly plan = signal<readonly ChatPlanStep[]>([]);
  /** What the model said between tool calls and its reasoning so far. */
  readonly thinking = signal('');

  /** Stop following on destroy. */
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
    this.onDone = onDone;
    this.grace = justSent ? START_GRACE_POLLS : 0;
    // A just-sent message is being answered: show it at once, not after the first event.
    this.running.set(justSent);
    this.source = this.openEvents(this.chat.eventsUrl(sessionId, justSent));
    if (this.source === null) {
      void this.poll(sessionId);
      return;
    }
    this.listen(this.source, sessionId);
  }

  /** Stop following. */
  stop(): void {
    if (this.timer !== null) {
      clearTimeout(this.timer);
      this.timer = null;
    }
    this.source?.close();
    this.source = null;
    this.sessionId = null;
    this.titling = false;
    this.running.set(false);
    this.clearProgress();
  }

  /**
   * Apply each pushed state; switch to polling if the stream breaks.
   *
   * @param source - Open event stream.
   * @param sessionId - Session id.
   */
  private listen(source: EventSource, sessionId: string): void {
    source.onmessage = (message: MessageEvent<string>): void => {
      if (this.sessionId === sessionId) {
        this.apply(JSON.parse(message.data) as ChatRunState);
      }
    };
    source.onerror = (): void => {
      if (this.sessionId !== sessionId || this.source !== source) {
        return;
      }
      source.close();
      this.source = null;
      void this.poll(sessionId);
    };
  }

  /**
   * Poll once and schedule the next poll while running.
   *
   * @param sessionId - Session id.
   */
  private async poll(sessionId: string): Promise<void> {
    let state: ChatRunState = { state: 'not_running' };
    try {
      state = await this.chat.runState(sessionId);
    } catch {
      // Backend restarted: treat as finished.
    }
    if (this.sessionId !== sessionId) {
      return;
    }
    if (state.state === 'not_running' && this.grace > 0) {
      this.grace -= 1;
      this.schedule(sessionId);
      return;
    }
    this.apply(state);
    if (this.sessionId === sessionId) {
      this.schedule(sessionId);
    }
  }

  /**
   * Poll again after a pause.
   *
   * @param sessionId - Session id.
   */
  private schedule(sessionId: string): void {
    this.timer = setTimeout(() => void this.poll(sessionId), POLL_MS);
  }

  /**
   * Show one state: progress, answer saved (title pending), or finished.
   *
   * @param state - Run state.
   */
  private apply(state: ChatRunState): void {
    if (state.state === 'running') {
      this.grace = 0;
      this.showProgress(state);
      return;
    }
    if (state.state === 'titling') {
      this.awaitTitle();
      return;
    }
    if (this.grace > 0 && this.source !== null) {
      // The stream itself waits for a just-sent message to start.
      return;
    }
    const changed = this.running() || this.titling;
    const onDone = this.onDone;
    this.stop();
    if (changed) {
      onDone();
    }
  }

  /**
   * Show the answer so far.
   *
   * @param state - Pushed or polled state.
   */
  private showProgress(state: ChatRunState): void {
    this.running.set(true);
    this.partial.set(state.answer ?? '');
    this.tools.set(parseToolCalls(state.tools));
    this.pending.set(state.pending ?? []);
    this.round.set(state.round ?? 0);
    this.maxRounds.set(state.max_rounds ?? 0);
    this.checking.set(state.phase === 'checking');
    this.plan.set(state.plan ?? []);
    this.thinking.set(state.thinking ?? '');
  }

  /** Answer saved, title pending: show the answer now, keep following quietly for the title. */
  private awaitTitle(): void {
    if (this.running()) {
      this.running.set(false);
      this.clearProgress();
      this.onDone();
    }
    this.titling = true;
  }

  /** Forget the progress of the answer. */
  private clearProgress(): void {
    this.partial.set('');
    this.tools.set([]);
    this.pending.set([]);
    this.round.set(0);
    this.maxRounds.set(0);
    this.checking.set(false);
    this.plan.set([]);
    this.thinking.set('');
  }
}
