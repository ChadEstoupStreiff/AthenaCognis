import { pruned, toggled, withRange } from './mail-selection';

describe('mail selection', () => {
  it('toggles one id', () => {
    expect([...toggled(new Set(['a']), 'b')]).toEqual(['a', 'b']);
    expect([...toggled(new Set(['a']), 'a')]).toEqual([]);
  });

  it('adds a shift-click range in both directions', () => {
    const ids = ['a', 'b', 'c', 'd'];
    expect([...withRange(new Set(), ids, 1, 3)]).toEqual(['b', 'c', 'd']);
    expect([...withRange(new Set(['a']), ids, 2, 0)]).toEqual(['a', 'b', 'c']);
  });

  it('drops ids no longer listed and keeps the same set otherwise', () => {
    const set = new Set(['a', 'b']);
    expect([...pruned(set, ['b', 'c'])]).toEqual(['b']);
    expect(pruned(set, ['a', 'b', 'c'])).toBe(set);
  });
});
