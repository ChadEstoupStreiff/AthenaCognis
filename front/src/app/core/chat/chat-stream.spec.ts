import { TestBed } from '@angular/core/testing';
import type { ChatRunState } from '@domain/contracts';
import { ChatApi } from './chat.api';
import { ChatStream } from './chat-stream';

const POLL_MS = 400;

describe('chat stream', () => {
  let states: ChatRunState[];

  beforeEach(() => {
    vi.useFakeTimers();
    states = [];
    TestBed.configureTestingModule({
      providers: [
        ChatStream,
        {
          provide: ChatApi,
          useValue: {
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
