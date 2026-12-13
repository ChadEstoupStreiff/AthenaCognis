import { aiQueryHits, type DiscoverRange } from './discover';
import type { Paper } from './paper';
import { type SearchHit } from './search';
import { asArray, asJson } from './sources';

/** Titles of the most relevant hits shown to the AI per query. */
export const AI_SAMPLE_TITLES = 6;
/** Kept papers listed to the AI for its feedback. */
export const AI_REPORT_PAPERS = 15;
/** Longest title sent to the AI. */
const MAX_TITLE_CHARS = 300;

/** One OpenAlex query run by the AI search. */
export interface AiQueryRun {
  /** 1-based, across rounds (matches the `AI query N` hit reasons). */
  readonly number: number;
  readonly round: number;
  readonly query: string;
  /** OpenAlex hits, null when OpenAlex rejected the query. */
  readonly total: number | null;
  /** Hits fetched, most relevant first. */
  readonly hits: readonly SearchHit[];
  /** Judged off-topic by the AI: its hits are dropped. */
  readonly discarded: boolean;
}

/** AI decision after a round. */
export interface AiRefinement {
  readonly done: boolean;
  /** Numbers of the queries to discard. */
  readonly discard: readonly number[];
  /** Next queries (empty when done). */
  readonly queries: readonly string[];
}

/** A query run as the backend reads it. */
export interface AiRunPayload {
  readonly number: number;
  readonly round: number;
  readonly query: string;
  readonly total: number | null;
  readonly titles: readonly string[];
  readonly discarded: boolean;
}

/**
 * OpenAlex filter of a publication period.
 *
 * @param range - Publication days.
 * @returns Filter.
 */
export function rangeFilter(range: DiscoverRange): string {
  return `from_publication_date:${range.from},to_publication_date:${range.to}`;
}

/**
 * Describe the runs to the backend: counts and sample titles, not whole hits.
 *
 * @param runs - Queries run.
 * @returns Payload.
 */
export function aiRunPayload(runs: readonly AiQueryRun[]): AiRunPayload[] {
  return runs.map(({ number, round, query, total, hits, discarded }) => ({
    number,
    round,
    query,
    total,
    titles: sampleTitles(hits, AI_SAMPLE_TITLES),
    discarded,
  }));
}

/**
 * Titles of the first hits, trimmed and capped.
 *
 * @param hits - Hits, most relevant first.
 * @param limit - Titles kept.
 * @returns Titles.
 */
export function sampleTitles(hits: readonly SearchHit[], limit: number): string[] {
  return hits
    .map((hit) => hit.info.title.trim().slice(0, MAX_TITLE_CHARS))
    .filter((title) => title !== '')
    .slice(0, limit);
}

/**
 * Read the AI decision answered by the backend (done when malformed).
 *
 * @param body - Backend answer.
 * @returns Decision.
 */
export function parseAiRefinement(body: unknown): AiRefinement {
  const json = asJson(body);
  const queries = asArray(json['queries']).filter(
    (query): query is string => typeof query === 'string' && query.trim() !== '',
  );
  const discard = asArray(json['discard']).filter(
    (number): number is number => typeof number === 'number' && Number.isInteger(number),
  );
  return { done: json['done'] !== false || queries.length === 0, discard, queries };
}

/**
 * Mark queries as discarded.
 *
 * @param runs - Queries run.
 * @param numbers - Numbers to discard.
 * @returns Runs.
 */
export function discardRuns(runs: readonly AiQueryRun[], numbers: readonly number[]): AiQueryRun[] {
  const dropped = new Set(numbers);
  return runs.map((run) => (dropped.has(run.number) ? { ...run, discarded: true } : run));
}

/**
 * Hits of the kept queries, tagged `AI query N`, merged, library papers dropped.
 *
 * @param runs - Queries run, numbered 1..n in order.
 * @param library - Library (excluded).
 * @returns Hits.
 */
export function aiSearchHits(runs: readonly AiQueryRun[], library: readonly Paper[]): SearchHit[] {
  return aiQueryHits(
    runs.map((run) => (run.discarded ? [] : run.hits)),
    library,
  );
}
