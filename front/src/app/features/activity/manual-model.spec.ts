import type { ActivityItem } from '@domain/contracts';
import { dayKey, entryMoment, manualDay } from './manual-model';

/**
 * Feed item with an id.
 *
 * @param id - Activity id.
 * @returns Item.
 */
function item(id: string): ActivityItem {
  return {
    id,
    source: 'manual',
    kind: 'journal',
    occurred_at: '2026-11-18T11:00:00',
    title: 'Day',
    summary: '',
    actors: [],
    link: null,
    details: {},
    ai_context: '',
  };
}

describe('manual model', () => {
  it('formats the local day with zero padding', () => {
    expect(dayKey(new Date(2026, 0, 5, 23, 30))).toBe('2026-01-05');
  });

  it('places the entry at local noon of its day', () => {
    const moment = entryMoment(new Date(2026, 10, 18, 7));
    expect(moment.getHours()).toBe(12);
    expect(dayKey(moment)).toBe('2026-11-18');
  });

  it('reads the day of a manual item only', () => {
    expect(dayKey(manualDay(item('manual:2026-11-18')) ?? new Date(0))).toBe('2026-11-18');
    expect(dayKey(manualDay(item('manual:2026-11-18:2')) ?? new Date(0))).toBe('2026-11-18');
    expect(manualDay(item('mail:42'))).toBeNull();
    expect(manualDay(item('manual:nope'))).toBeNull();
  });
});
