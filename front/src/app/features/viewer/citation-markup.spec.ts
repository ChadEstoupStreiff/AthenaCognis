import type { SummaryCitation } from '@domain/contracts';
import { renderMarkdown } from '../../shared/text/markdown';
import { citationMarkup, citationNumberOf } from './citation-markup';

const CITATION: SummaryCitation = {
  number: 2,
  first_sentence: 4,
  last_sentence: 4,
  status: 'fuzzy',
  text: 'grew by 14%',
  before: 'Revenue ',
  after: ' in 2025',
  page: null,
  rects: [],
};

describe('citationMarkup', () => {
  it('turns known markers into chips and drops unknown ones', () => {
    const markup = citationMarkup('Up[c2]. Down[c9].', [CITATION]);
    expect(markup).toContain('data-cite="2"');
    expect(markup).toContain('class="ac-cite fuzzy"');
    expect(markup).not.toContain('[c9]');
    expect(markup.endsWith('Down.')).toBe(true);
  });

  it('survives Markdown rendering and sanitizing', () => {
    const html = renderMarkdown(citationMarkup('**Up**[c2].', [CITATION]));
    const host = document.createElement('div');
    host.innerHTML = html;
    const chip = host.querySelector<HTMLElement>('sup.ac-cite');
    expect(chip?.dataset['cite']).toBe('2');
    expect(chip?.getAttribute('role')).toBe('button');
    expect(chip?.getAttribute('tabindex')).toBe('0');
  });
});

describe('citationNumberOf', () => {
  it('reads the number of a chip or its child, null elsewhere', () => {
    const host = document.createElement('div');
    host.innerHTML = citationMarkup('A[c2]', [CITATION]);
    const chip = host.querySelector('sup');
    expect(citationNumberOf(chip)).toBe(2);
    expect(citationNumberOf(host)).toBeNull();
    expect(citationNumberOf(null)).toBeNull();
  });
});
