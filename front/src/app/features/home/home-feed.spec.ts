import type {
  ActivityItem,
  CalendarRecord,
  DayStatus,
  MailSummary,
  Project,
} from '@domain/contracts';
import {
  activityStrip,
  daySchedule,
  mailToHandle,
  mailWhen,
  missingDays,
  nowIndex,
  openTodos,
  parseNaiveUtc,
  stripSpan,
} from './home-feed';

const DAY = '2026-11-30';

/**
 * Naive UTC string of a local time on {@link DAY}.
 *
 * @param hours - Local hour.
 * @param minutes - Local minutes.
 * @returns ISO datetime without zone.
 */
function naiveUtc(hours: number, minutes = 0): string {
  return new Date(2026, 10, 30, hours, minutes).toISOString().slice(0, -1);
}

const event = (overrides: Partial<ActivityItem>): ActivityItem => ({
  id: 'e',
  source: 'agenda',
  kind: 'event',
  occurred_at: naiveUtc(10),
  title: 'Meeting',
  summary: '',
  actors: [],
  link: null,
  details: { duration: '1 h' },
  ai_context: '',
  ...overrides,
});

const record = (overrides: Partial<CalendarRecord>): CalendarRecord => ({
  id: 'r',
  project: 'Thesis',
  projects: ['Thesis'],
  tags: [],
  date: DAY,
  startTime: '09:00',
  hours: 2,
  title: 'Writing',
  description: '',
  location: '',
  attendees: '',
  contacts: [],
  ...overrides,
});

const mail = (overrides: Partial<MailSummary>): MailSummary => ({
  id: 'm',
  contact_id: null,
  account_id: 'a',
  sender_email: 'a@b.c',
  sender_name: 'A',
  subject: 'Hello',
  date: '2026-11-30T08:00:00Z',
  snippet: '',
  category: 'person',
  is_read: true,
  is_flagged: false,
  is_pinned: false,
  activity_flagged_at: null,
  mailbox: 'inbox',
  trashed_at: null,
  recipients: '',
  has_attachments: false,
  summary: null,
  needs_reply: null,
  suggested_action: null,
  preview_title: null,
  preview_text: null,
  sender_flag: 'normal',
  priority: 'normal',
  ...overrides,
});

const status = (day: string, overrides: Partial<DayStatus> = {}): DayStatus => ({
  day,
  state: null,
  reason: null,
  off: null,
  ...overrides,
});

describe('parseNaiveUtc', () => {
  it('reads zone-less datetimes as UTC and keeps explicit zones', () => {
    expect(parseNaiveUtc('2026-11-30T10:00:00').toISOString()).toBe('2026-11-30T10:00:00.000Z');
    expect(parseNaiveUtc('2026-11-30T10:00:00+01:00').toISOString()).toBe(
      '2026-11-30T09:00:00.000Z',
    );
  });
});

describe('daySchedule', () => {
  it('merges events and records by local start, all-day first, other days dropped', () => {
    const entries = daySchedule(
      [
        event({ id: 'late', occurred_at: naiveUtc(14, 30), details: { location: 'Room 2' } }),
        event({
          id: 'all',
          kind: 'all_day',
          title: 'Conference',
          occurred_at: '2026-11-29T00:00:00',
        }),
        event({ id: 'other', occurred_at: new Date(2026, 11, 1, 10).toISOString().slice(0, -1) }),
        event({ id: 'maybe', details: { duration: '1 h', status: 'tentative' } }),
      ],
      [record({})],
      DAY,
      true,
    );
    expect(entries.map((entry) => entry.id)).toEqual(['all', 'record:r', 'maybe', 'late']);
    expect(entries[0]).toMatchObject({ time: null, detail: 'All day' });
    expect(entries[1]).toMatchObject({ time: '09:00', detail: '2h logged', project: 'Thesis' });
    expect(entries[2]?.tentative).toBe(true);
    expect(entries[3]).toMatchObject({ time: '14:30', detail: 'Room 2' });
  });

  it('drops all-day events started earlier unless ongoing ones are kept', () => {
    const allDay = event({ kind: 'all_day', occurred_at: '2026-11-29T00:00:00' });
    expect(daySchedule([allDay], [], DAY, false)).toEqual([]);
    expect(daySchedule([allDay], [], '2026-11-28', true)).toEqual([]);
  });

  it('keeps records without a start and drops an empty project', () => {
    const [entry] = daySchedule([], [record({ startTime: null, project: '' })], DAY, true);
    expect(entry).toMatchObject({ time: null, minutes: -1, project: null });
  });
});

describe('nowIndex', () => {
  it('points at the first entry starting after now', () => {
    const entries = daySchedule(
      [event({ id: 'a', occurred_at: naiveUtc(9) }), event({ id: 'b', occurred_at: naiveUtc(15) })],
      [],
      DAY,
      true,
    );
    expect(nowIndex(entries, new Date(2026, 10, 30, 12))).toBe(1);
    expect(nowIndex(entries, new Date(2026, 10, 30, 8))).toBe(0);
    expect(nowIndex(entries, new Date(2026, 10, 30, 20))).toBe(2);
  });
});

describe('mailToHandle', () => {
  it('keeps unread, flagged or reply-needed mail up to the limit', () => {
    const rows = mailToHandle(
      [
        mail({ id: 'read' }),
        mail({ id: 'unread', is_read: false }),
        mail({ id: 'reply', needs_reply: true }),
        mail({ id: 'flag', is_flagged: true }),
      ],
      2,
    );
    expect(rows.map((row) => row.id)).toEqual(['unread', 'reply']);
  });
});

describe('mailWhen', () => {
  it('shows a time today, a date otherwise, nothing when invalid', () => {
    const now = new Date(2026, 10, 30, 18);
    expect(mailWhen(new Date(2026, 10, 30, 8, 5).toISOString(), now)).toBe('08:05');
    expect(mailWhen(new Date(2026, 10, 2).toISOString(), now)).not.toContain(':');
    expect(mailWhen('nope', now)).toBe('');
  });
});

describe('openTodos', () => {
  it('lists open, non-empty items with their project color', () => {
    const projects: Project[] = [
      {
        name: 'P',
        description: '',
        color: '',
        notes: '',
        todo: [
          { done: false, task: 'Open' },
          { done: true, task: 'Done' },
          { done: false, task: '  ' },
        ],
      },
    ];
    expect(openTodos(projects, () => '#fff')).toEqual([
      { project: 'P', color: '#fff', task: 'Open' },
    ]);
  });
});

describe('activityStrip', () => {
  it('spans fourteen days ending today', () => {
    expect(stripSpan(new Date(2026, 10, 30))).toEqual({ first: '2026-11-17', last: DAY });
  });

  it('marks missing past days, pending today and off days', () => {
    const today = new Date(2026, 10, 30, 12);
    const days = activityStrip(
      [
        status('2026-11-26', { state: 'generated' }),
        status('2026-11-27', { state: 'failed', reason: 'quota' }),
        status('2026-11-28'),
        status('2026-11-29', { off: 'Weekend' }),
        status(DAY),
        status('bad'),
      ],
      today,
    );
    expect(days.map((day) => day.state)).toEqual([
      'generated',
      'failed',
      'missing',
      'off',
      'pending',
    ]);
    expect(days[1]?.title).toContain('(quota)');
    expect(missingDays(days)).toBe(2);
  });
});
