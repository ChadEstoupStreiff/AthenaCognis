import {
  matchSearchHistory,
  pushSearchHistory,
  readSearchHistory,
  SEARCH_HISTORY_LIMIT,
  writeSearchHistory,
} from './search-history';

describe('pushSearchHistory', () => {
  it('puts the newest query first, trimmed', () => {
    expect(pushSearchHistory(['a', 'b'], '  c ')).toEqual(['c', 'a', 'b']);
  });

  it('moves a repeated query to the front, ignoring case', () => {
    expect(pushSearchHistory(['a', 'Foo', 'b'], 'foo')).toEqual(['foo', 'a', 'b']);
  });

  it('ignores blank queries', () => {
    expect(pushSearchHistory(['a'], '   ')).toEqual(['a']);
  });

  it('keeps the last ten queries', () => {
    let history: string[] = [];
    for (let index = 0; index < SEARCH_HISTORY_LIMIT + 5; index++) {
      history = pushSearchHistory(history, `q${String(index)}`);
    }
    expect(history).toHaveLength(SEARCH_HISTORY_LIMIT);
    expect(history[0]).toBe('q14');
    expect(history.at(-1)).toBe('q5');
  });
});

describe('matchSearchHistory', () => {
  it('returns everything for an empty input', () => {
    expect(matchSearchHistory(['a', 'b'], '')).toEqual(['a', 'b']);
  });

  it('filters by substring and hides the exact current text', () => {
    expect(matchSearchHistory(['transformer', 'Trans', 'cnn'], 'trans')).toEqual(['transformer']);
  });
});

describe('readSearchHistory / writeSearchHistory', () => {
  beforeEach(() => {
    localStorage.clear();
  });

  it('round-trips entries per key', () => {
    writeSearchHistory('mail', ['x', 'y']);
    expect(readSearchHistory('mail')).toEqual(['x', 'y']);
    expect(readSearchHistory('people')).toEqual([]);
  });

  it('drops corrupted or non-string data', () => {
    localStorage.setItem('ac.search-history.mail', '{oops');
    expect(readSearchHistory('mail')).toEqual([]);
    localStorage.setItem('ac.search-history.mail', JSON.stringify(['ok', 3]));
    expect(readSearchHistory('mail')).toEqual(['ok']);
  });
});
