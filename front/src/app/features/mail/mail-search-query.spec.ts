import { EMPTY_FILTERS } from './mail-filters';
import {
  commitDraft,
  composeQuery,
  mergeFilters,
  operatorToken,
  parseSearch,
  splitDraft,
} from './mail-search-query';

describe('parseSearch', () => {
  it('splits operators from free text', () => {
    const parsed = parseSearch('invoice from:ann to:team@x.org subject:Q3 march');
    expect(parsed.text).toBe('invoice march');
    expect(parsed.filters).toEqual({ fromText: 'ann', toText: 'team@x.org', subjectText: 'Q3' });
    expect(parsed.operators.map((operator) => operator.label)).toEqual([
      'From: ann',
      'To: team@x.org',
      'Subject: Q3',
    ]);
  });

  it('reads quoted values', () => {
    const parsed = parseSearch('from:"Ann Lee" subject:"q3 report"');
    expect(parsed.filters).toEqual({ fromText: 'Ann Lee', subjectText: 'q3 report' });
    expect(parsed.operators[0]?.token).toBe('from:"Ann Lee"');
    expect(parsed.text).toBe('');
  });

  it('maps state, attachment, date and category operators', () => {
    expect(parseSearch('is:unread has:attachment category:newsletter').filters).toEqual({
      unread: 'yes',
      attachments: 'yes',
      category: 'newsletter',
    });
    expect(parseSearch('IS:Read -has:files').filters).toEqual({ unread: 'no', attachments: 'no' });
    expect(parseSearch('-is:unread').filters).toEqual({ unread: 'no' });
    expect(parseSearch('after:2026-11-01 before:2026-11-30').filters).toEqual({
      since: '2026-11-01',
      until: '2026-11-30',
    });
  });

  it('keeps unknown or invalid operators as free text', () => {
    const parsed = parseSearch('https://x.org after:yesterday is:starred category:x -from:bob');
    expect(parsed.filters).toEqual({});
    expect(parsed.operators).toEqual([]);
    expect(parsed.text).toBe('https://x.org after:yesterday is:starred category:x -from:bob');
  });

  it('lets the last of a repeated operator win', () => {
    expect(parseSearch('from:ann from:bob').filters).toEqual({ fromText: 'bob' });
  });
});

describe('search bar helpers', () => {
  it('overrides panel filters with typed ones', () => {
    const panel = { ...EMPTY_FILTERS, fromText: 'panel', unread: 'yes' } as const;
    expect(mergeFilters(panel, { fromText: 'typed' })).toEqual({ ...panel, fromText: 'typed' });
  });

  it('cuts the text at the word being typed, quotes included', () => {
    expect(splitDraft('invoice from:ama')).toEqual({ head: 'invoice ', word: 'from:ama' });
    expect(splitDraft('from:"Ann L')).toEqual({ head: '', word: 'from:"Ann L' });
    expect(splitDraft('from:"Ann Lee" ')).toEqual({ head: 'from:"Ann Lee" ', word: '' });
  });

  it('turns finished operators into pills, keeping the word being typed', () => {
    const committed = commitDraft('invoice is:unread from:am');
    expect(committed.operators.map((operator) => operator.token)).toEqual(['is:unread']);
    expect(committed.text).toBe('invoice from:am');
    expect(commitDraft('invoice ')).toEqual({ operators: [], text: 'invoice ' });
  });

  it('composes the query and quotes values with spaces', () => {
    const pills = parseSearch('from:ann is:unread').operators;
    expect(composeQuery(pills, ' march ')).toBe('from:ann is:unread march');
    expect(operatorToken('from', 'Ann Lee')).toBe('from:"Ann Lee"');
    expect(operatorToken('to', 'a@x.org')).toBe('to:a@x.org');
  });
});
