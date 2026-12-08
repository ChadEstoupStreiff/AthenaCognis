import { TestBed } from '@angular/core/testing';
import { DataSync } from '../state/data-sync.service';
import {
  MAIL_EVENT,
  MAIL_EVENT_SOURCE,
  MAIL_EVENTS_PATH,
  MAIL_EVENTS_REOPEN_MS,
  MailEvents,
} from './mail-events';

const OPEN = 1;
const CLOSED = 2;

/** EventSource stand-in whose events the test fires. */
class FakeSource extends EventTarget {
  readyState = OPEN;
  closed = false;

  /**
   * Record the URL.
   *
   * @param url - Stream URL.
   */
  constructor(readonly url: string) {
    super();
  }

  /** Mark the stream closed. */
  close(): void {
    this.closed = true;
  }

  /**
   * Fire an event by name.
   *
   * @param name - Event name.
   */
  emit(name: string): void {
    this.dispatchEvent(new Event(name));
  }
}

describe('MailEvents', () => {
  let sources: FakeSource[];

  beforeEach(() => {
    sources = [];
    TestBed.configureTestingModule({
      providers: [
        {
          provide: MAIL_EVENT_SOURCE,
          useValue: (url: string) => {
            const source = new FakeSource(url);
            sources.push(source);
            return source as unknown as EventSource;
          },
        },
      ],
    });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('refreshes mail views on each pushed change', () => {
    const events = TestBed.inject(MailEvents);
    const version = TestBed.inject(DataSync).version('mail');
    expect(sources[0]?.url).toBe(`/api${MAIL_EVENTS_PATH}`);
    sources[0]?.emit('open');
    expect(events.connected()).toBe(true);
    expect(version()).toBe(0);
    sources[0]?.emit(MAIL_EVENT);
    expect(version()).toBe(1);
  });

  it('re-reads missed mail after a reconnect', () => {
    const events = TestBed.inject(MailEvents);
    const version = TestBed.inject(DataSync).version('mail');
    sources[0]?.emit('open');
    sources[0]?.emit('error');
    expect(events.connected()).toBe(false);
    sources[0]?.emit('open');
    expect(version()).toBe(1);
  });

  it('reopens a stream the browser gave up on', () => {
    vi.useFakeTimers();
    TestBed.inject(MailEvents);
    const first = sources[0];
    if (first === undefined) {
      throw new Error('no stream opened');
    }
    first.readyState = CLOSED;
    first.emit('error');
    first.emit('error');
    vi.advanceTimersByTime(MAIL_EVENTS_REOPEN_MS);
    expect(sources).toHaveLength(2);
  });
});
