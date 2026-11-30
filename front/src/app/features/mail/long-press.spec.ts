import { LongPressTracker } from './long-press';

describe('LongPressTracker', () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('fires after the hold time and swallows the next click once', () => {
    const tracker = new LongPressTracker(500, 8);
    const fired = vi.fn();
    tracker.start(0, 0, fired);
    vi.advanceTimersByTime(499);
    expect(fired).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    expect(fired).toHaveBeenCalledTimes(1);
    expect(tracker.consumeFired()).toBe(true);
    expect(tracker.consumeFired()).toBe(false);
  });

  it('does not fire when released early or moved too far', () => {
    const tracker = new LongPressTracker(500, 8);
    const fired = vi.fn();
    tracker.start(0, 0, fired);
    tracker.cancel();
    tracker.start(0, 0, fired);
    tracker.move(5, 5);
    tracker.move(10, 0);
    vi.advanceTimersByTime(1000);
    expect(fired).not.toHaveBeenCalled();
    expect(tracker.consumeFired()).toBe(false);
  });

  it('forgets a long press when the next press starts', () => {
    const tracker = new LongPressTracker(500, 8);
    tracker.start(0, 0, () => undefined);
    vi.advanceTimersByTime(500);
    tracker.start(0, 0, () => undefined);
    expect(tracker.hasFired()).toBe(false);
    expect(tracker.consumeFired()).toBe(false);
  });
});
