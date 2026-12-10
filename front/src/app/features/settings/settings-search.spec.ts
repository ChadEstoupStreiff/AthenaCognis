import {
  editDistance,
  matchesSearch,
  normalizeText,
  parseQuery,
  prepareText,
} from './settings-search';

const matches = (query: string, text: string): boolean =>
  matchesSearch(parseQuery(query), prepareText(text));

describe('settings search', () => {
  it('normalizes case, accents and punctuation', () => {
    expect(normalizeText('  Défaut “Based on”! ')).toBe('defaut based on');
  });

  it('matches word starts, not word middles', () => {
    expect(matches('rout', 'Folder routing')).toBe(true);
    expect(matches('ai', 'Mail assistant')).toBe(false);
    expect(matches('ai', 'AI titles')).toBe(true);
  });

  it('requires every query word', () => {
    expect(matches('mail routing', 'Mail Folder routing')).toBe(true);
    expect(matches('mail routing', 'Mail Preview')).toBe(false);
  });

  it('tolerates typos in long enough words', () => {
    expect(matches('rotuing', 'AI routing')).toBe(true);
    expect(matches('transcriptoin', 'Transcription')).toBe(true);
    expect(matches('thme', 'Theme')).toBe(false);
  });

  it('finds settings through synonyms and plurals', () => {
    expect(matches('dark', 'Theme')).toBe(true);
    expect(matches('whisper', 'Transcription')).toBe(true);
    expect(matches('passwords', 'Change password')).toBe(true);
    expect(matches('summaries', 'Summary')).toBe(true);
  });

  it('matches everything for an empty query', () => {
    expect(parseQuery('  ')).toEqual([]);
    expect(matches('', 'anything')).toBe(true);
  });

  it('counts edits and swaps', () => {
    expect(editDistance('routing', 'rotuing', 2)).toBe(1);
    expect(editDistance('mail', 'main', 1)).toBe(1);
    expect(editDistance('abc', 'xyz', 1)).toBe(2);
  });
});
