import {
  categoryPicked,
  DEFAULT_DIGEST_PARTS,
  DIGEST_PART_CATEGORIES,
  DIGEST_PARTS,
  orderParts,
  partLabel,
  toggleCategory,
  toggleEveryPart,
  togglePart,
} from './digest-parts';

const mailCategory = DIGEST_PART_CATEGORIES[0]!;

describe('morning digest parts', () => {
  it('mirrors the backend part order', () => {
    expect(DIGEST_PARTS.map((part) => part.key)).toEqual([
      'mail',
      'mail_reply',
      'outbox',
      'agenda',
      'tasks',
      'week',
      'boards',
      'projects',
      'notes',
      'activity',
      'activity_summary',
      'activity_status',
      'activity_journal',
      'activity_sources',
      'jobs',
      'ai_usage',
      'system',
      'daily_text',
    ]);
  });

  it('has unique icons and offers every default part', () => {
    const icons = DIGEST_PARTS.map((part) => part.icon);
    expect(new Set(icons).size).toBe(icons.length);
    expect(orderParts(DEFAULT_DIGEST_PARTS)).toEqual([...DEFAULT_DIGEST_PARTS]);
  });

  it('keeps known parts once, in display order', () => {
    expect(orderParts(['tasks', 'nope', 'mail', 'mail'])).toEqual(['mail', 'tasks']);
  });

  it('toggles one part in display order', () => {
    expect(togglePart(['tasks'], 'mail')).toEqual(['mail', 'tasks']);
    expect(togglePart(['mail', 'tasks'], 'mail')).toEqual(['tasks']);
  });

  it('picks a whole category, then unpicks it', () => {
    const picked = toggleCategory(['tasks'], mailCategory);
    expect(picked).toEqual(['mail', 'mail_reply', 'outbox', 'tasks']);
    expect(categoryPicked(picked, mailCategory)).toBe(true);
    expect(toggleCategory(picked, mailCategory)).toEqual(['tasks']);
  });

  it('picks every part, then none', () => {
    const every = toggleEveryPart(['mail']);
    expect(every).toHaveLength(DIGEST_PARTS.length);
    expect(toggleEveryPart(every)).toEqual([]);
  });

  it('labels parts and falls back to the key', () => {
    expect(partLabel('week')).toBe('Week ahead');
    expect(partLabel('nope')).toBe('nope');
  });
});
