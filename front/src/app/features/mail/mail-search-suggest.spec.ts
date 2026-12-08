import type { MailAddressSuggestion } from '@domain/contracts';
import { cycleIndex } from './mail-search-bar.component';
import {
  addressContext,
  addressSuggestions,
  isoDay,
  localSuggestions,
} from './mail-search-suggest';

const TODAY = new Date(2026, 11, 7);
const AMAZON: MailAddressSuggestion = {
  email: 'confirmation-commande@amazon.fr',
  name: 'Amazon.fr',
  count: 12,
  last_date: '2026-12-01',
};

describe('search suggestions', () => {
  it('offers every operator on an empty bar', () => {
    const rows = localSuggestions('', '', '', [], TODAY);
    expect(rows.map((row) => row.insert)).toContain('from:');
    expect(rows.every((row) => row.kind === 'operator')).toBe(true);
  });

  it('completes operator names, keeping a negation', () => {
    expect(localSuggestions('fr', 'fr', 'fr', [], TODAY).map((row) => row.insert)).toEqual([
      'from:',
    ]);
    const negated = localSuggestions('-ha', '-ha', '-ha', [], TODAY)[0];
    expect(negated?.insert).toBe('-has:attachment');
    expect(negated?.commits).toBe(true);
  });

  it('hides operators after free words, shows matching history', () => {
    const rows = localSuggestions('', 'invoice ', 'invoice', ['invoice march', 'other'], TODAY);
    expect(rows.map((row) => [row.kind, row.insert])).toEqual([['history', 'invoice march']]);
  });

  it('completes keyword and date values', () => {
    expect(localSuggestions('is:un', 'is:un', 'is:un', [], TODAY).map((row) => row.insert)).toEqual(
      ['is:unread'],
    );
    expect(
      localSuggestions('after:', 'after:', 'after:', [], TODAY).map((row) => row.insert),
    ).toEqual(['after:2026-12-07', 'after:2026-11-30', 'after:2026-11-07']);
    expect(localSuggestions('subject:x', 'subject:x', 'subject:x', [], TODAY)).toEqual([]);
  });

  it('turns addresses into finished from: operators', () => {
    const context = addressContext('from:"Ama');
    expect(context).toEqual({ name: 'from', value: 'Ama' });
    expect(addressContext('subject:x')).toBeNull();
    const [row] = addressSuggestions({ name: 'from', value: '' }, [AMAZON]);
    expect(row).toMatchObject({
      label: 'Amazon.fr',
      detail: AMAZON.email,
      insert: `from:${AMAZON.email}`,
      commits: true,
    });
  });

  it('formats local days', () => {
    expect(isoDay(new Date(2026, 0, 5))).toBe('2026-01-05');
  });

  it('cycles the highlighted row through "none"', () => {
    expect(cycleIndex(-1, 1, 3)).toBe(0);
    expect(cycleIndex(2, 1, 3)).toBe(-1);
    expect(cycleIndex(-1, -1, 3)).toBe(2);
    expect(cycleIndex(0, -1, 3)).toBe(-1);
  });
});
