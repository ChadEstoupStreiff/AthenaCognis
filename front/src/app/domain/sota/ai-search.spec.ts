import {
  AI_SAMPLE_TITLES,
  type AiQueryRun,
  aiRunPayload,
  aiSearchHits,
  discardRuns,
  parseAiRefinement,
  rangeFilter,
  sampleTitles,
} from './ai-search';
import { EMPTY_INFO, type Paper } from './paper';
import { openalexToHit, type SearchHit } from './search';

/**
 * Build a hit from an OpenAlex work.
 *
 * @param id - Short id.
 * @param title - Title.
 * @returns Hit.
 */
function makeHit(id: string, title: string): SearchHit {
  return openalexToHit({
    id: `https://openalex.org/${id}`,
    doi: `https://doi.org/10.1/${id}`,
    display_name: title,
    publication_year: 2026,
  });
}

/**
 * Build a query run.
 *
 * @param number - Query number.
 * @param hits - Hits.
 * @param total - OpenAlex hits, null when rejected.
 * @returns Run.
 */
function makeRun(number: number, hits: SearchHit[], total: number | null = 10): AiQueryRun {
  return { number, round: 1, query: `q${String(number)}`, total, hits, discarded: false };
}

describe('AI search', () => {
  it('writes the OpenAlex filter of a period', () => {
    expect(rangeFilter({ from: '2026-01-01', to: '2026-12-13' })).toBe(
      'from_publication_date:2026-01-01,to_publication_date:2026-12-13',
    );
  });

  it('samples trimmed non-empty titles, capped', () => {
    const hits = [makeHit('W1', '  First  '), makeHit('W2', ''), makeHit('W3', 'Third')];
    expect(sampleTitles(hits, 5)).toEqual(['First', 'Third']);
    expect(sampleTitles(hits, 1)).toEqual(['First']);
  });

  it('describes runs to the backend without whole hits', () => {
    const many = Array.from({ length: AI_SAMPLE_TITLES + 3 }, (_, index) =>
      makeHit(`W${String(index)}`, `T${String(index)}`),
    );
    const [payload] = aiRunPayload([makeRun(1, many, null)]);
    expect(payload).toEqual({
      number: 1,
      round: 1,
      query: 'q1',
      total: null,
      titles: many.slice(0, AI_SAMPLE_TITLES).map((hit) => hit.info.title),
      discarded: false,
    });
  });

  it('reads the AI decision, done when malformed or without query', () => {
    expect(
      parseAiRefinement({ done: false, discard: [2, 'x', 1.5], queries: ['a', ' ', 3] }),
    ).toEqual({ done: false, discard: [2], queries: ['a'] });
    expect(parseAiRefinement({ done: false, queries: [] }).done).toBe(true);
    expect(parseAiRefinement(null)).toEqual({ done: true, discard: [], queries: [] });
  });

  it('drops the hits of discarded queries and keeps query numbers', () => {
    const library: Paper[] = [
      { path: '/shared/2026-01-01/uploads/o.pdf', info: { ...EMPTY_INFO, title: 'Owned' } },
    ];
    const runs = discardRuns(
      [
        makeRun(1, [makeHit('W1', 'Off topic')]),
        makeRun(2, [makeHit('W2', 'Good'), makeHit('W3', 'Owned')]),
      ],
      [1],
    );
    expect(runs.map((run) => run.discarded)).toEqual([true, false]);
    const hits = aiSearchHits(runs, library);
    expect(hits.map((hit) => hit.info.title)).toEqual(['Good']);
    expect(hits[0]?.reasons).toEqual(['AI query 2']);
  });
});
