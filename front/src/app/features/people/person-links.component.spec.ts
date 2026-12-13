import type { LinkedRecord } from '../../core/people/contacts.api';
import { dayOf, totalHours } from './person-links.component';

describe('person links', () => {
  it('keeps the day of a moment, empty when unset', () => {
    expect(dayOf('2026-03-01T09:30:00')).toBe('2026-03-01');
    expect(dayOf(null)).toBe('');
  });

  it('sums the hours spent together', () => {
    const records = [{ hours: 1.5 }, { hours: 0.25 }] as LinkedRecord[];
    expect(totalHours(records)).toBe(1.75);
  });
});
