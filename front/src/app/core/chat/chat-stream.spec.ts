import { TestBed } from '@angular/core/testing';
import type { ChatRunState } from '@domain/contracts';
import { ChatApi } from './chat.api';
import { ChatStream, EVENT_SOURCE_FACTORY } from './chat-stream';

const POLL_MS = 400;

describe('chat stream', () => {
  let states: ChatRunState[];

  beforeEach(() => {
    vi.useFakeTimers();
    states = [];
    TestBed.configureTestingModule({
      providers: [
        ChatStream,
        { provide: EVENT_SOURCE_FACTORY, useValue: () => null },
        {
          provide: ChatApi,
          useValue: {
            eventsUrl: (): string => '/events',
            runState: (): Promise<ChatRunState> =>
              Promise.resolve(states.shift() ?? { state: 'not_running' }),
          },
        },
      ],
    });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('reloads when the answer is saved, then again once the title is chosen', async () => {
    states = [
      { state: 'running', answer: 'Hel' },
      { state: 'titling' },
      { state: 'titling' },
      { state: 'not_running' },
    ];
    const stream = TestBed.inject(ChatStream);
    const done = vi.fn();
    stream.follow('s1', done);
    await vi.advanceTimersByTimeAsync(0);
    expect(stream.partial()).toBe('Hel');
    await vi.advanceTimersByTimeAsync(POLL_MS);
    expect(stream.running()).toBe(false);
    expect(done).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(POLL_MS * 2);
    expect(done).toHaveBeenCalledTimes(2);
  });

  it('stays silent when nothing runs', async () => {
    const stream = TestBed.inject(ChatStream);
    const done = vi.fn();
    stream.follow('s1', done);
    await vi.advanceTimersByTimeAsync(POLL_MS * 2);
    expect(done).not.toHaveBeenCalled();
  });
});

/** Event stream driven by the test. */
class FakeEventSource {
  onmessage: ((message: MessageEvent<string>) => void) | null = null;
  onerror: (() => void) | null = null;
  closed = false;

  /**
   * Push one state.
   *
   * @param state - Run state.
   */
  push(state: ChatRunState): void {
    this.onmessage?.(new MessageEvent('message', { data: JSON.stringify(state) }));
  }

  /** Close the stream. */
  close(): void {
    this.closed = true;
  }
}

describe('chat stream over server-sent events', () => {
  let source: FakeEventSource;
  let polls: number;

  beforeEach(() => {
    vi.useFakeTimers();
    source = new FakeEventSource();
    polls = 0;
    TestBed.configureTestingModule({
      providers: [
        ChatStream,
        { provide: EVENT_SOURCE_FACTORY, useValue: () => source as unknown as EventSource },
        {
          provide: ChatApi,
          useValue: {
            eventsUrl: (): string => '/events',
            runState: (): Promise<ChatRunState> => {
              polls += 1;
              return Promise.resolve({ state: 'not_running' });
            },
          },
        },
      ],
    });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('shows pushed progress and rounds, then reloads once saved', () => {
    const stream = TestBed.inject(ChatStream);
    const done = vi.fn();
    stream.follow('s1', done, true);
    source.push({ state: 'not_running' });
    expect(stream.running()).toBe(true);
    source.push({ state: 'running', answer: 'Hel', round: 2, max_rounds: 6 });
    expect([stream.partial(), stream.round(), stream.maxRounds()]).toEqual(['Hel', 2, 6]);
    source.push({
      state: 'running',
      answer: 'Hello',
      phase: 'checking',
      plan: [{ text: 'Look up', status: 'done', note: '' }],
      thinking: 'Let me check your projects.',
    });
    expect(stream.thinking()).toBe('Let me check your projects.');
    expect(stream.checking()).toBe(true);
    expect(stream.plan().map((step) => step.status)).toEqual(['done']);
    source.push({ state: 'not_running' });
    expect(done).toHaveBeenCalledTimes(1);
    expect(source.closed).toBe(true);
    expect(polls).toBe(0);
  });

  it('falls back to polling when the stream breaks', async () => {
    const stream = TestBed.inject(ChatStream);
    stream.follow('s1', vi.fn());
    source.onerror?.();
    await vi.advanceTimersByTimeAsync(0);
    expect(source.closed).toBe(true);
    expect(polls).toBe(1);
  });
});
