import type { TimelineEvent } from '@domain/contracts';
import { countByKind, eventDay, groupByMonth } from './timeline-model';

const EVENTS: TimelineEvent[] = [
  { kind: 'mail', date: '2026-03-01T10:00:00', title: 'Hi', detail: 'a@b', ref: 'm' },
  { kind: 'time', date: '2026-01-10T09:00:00', title: 'Meet', detail: '2 h', ref: 'r' },
  { kind: 'file', date: '2026-01-05T00:00:00', title: 'plan.pdf', detail: null, ref: '/f' },
];

describe('timeline model', () => {
  it('groups by month in order', () => {
    const months = groupByMonth(EVENTS, new Set());
    expect(months.map((month) => month.key)).toEqual(['2026-03', '2026-01']);
    expect(months[1]?.events).toHaveLength(2);
  });

  it('drops hidden kinds and empty months', () => {
    expect(groupByMonth(EVENTS, new Set(['mail'])).map((month) => month.key)).toEqual(['2026-01']);
  });

  it('counts kinds and reads days', () => {
    expect(countByKind(EVENTS).get('time')).toBe(1);
    const [first] = EVENTS;
    expect(first === undefined ? '' : eventDay(first)).toBe('2026-03-01');
  });
});
