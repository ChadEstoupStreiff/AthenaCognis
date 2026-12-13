import { inject, Injectable } from '@angular/core';
import {
  AI_REPORT_PAPERS,
  type AiQueryRun,
  type AiRefinement,
  aiRunPayload,
  aiSearchHits,
  asArray,
  asJson,
  asText,
  discardRuns,
  type DiscoverRange,
  openalexToHit,
  type Paper,
  parseAiRefinement,
  rangeFilter,
  sampleTitles,
  type SearchHit,
} from '@domain/sota';
import { toApiProblem } from '../api/api-error';
import { ApiClient, backendUrl } from '../api/api-client';
import { getJson, OPENALEX_URL } from './http';
import type { AiContextKind, DiscoverOutcome } from './sota-discover';
import { OPENALEX_SELECT } from './sota-search';

/** Results fetched per AI query (several queries run per round). */
const CANDIDATES_PER_AI_QUERY = 25;
const QUERIES_URL = backendUrl('/research/ai-queries');
const REFINE_URL = backendUrl('/research/ai-refine');
const REPORT_URL = backendUrl('/research/ai-report');

/** Progress callback: one short status line. */
export type AiProgress = (status: string) => void;

/** What the AI search is about. */
interface AiTarget {
  readonly context: string;
  readonly kind: AiContextKind;
}

/**
 * Plural suffix of a count.
 *
 * @param count - Count.
 * @param one - Singular form.
 * @param many - Plural form.
 * @returns Count and word.
 */
function plural(count: number, one: string, many: string): string {
  return `${String(count)} ${count === 1 ? one : many}`;
}

/**
 * Message of a failed backend AI step.
 *
 * @param error - Failure.
 * @returns Message.
 */
function failureMessage(error: unknown): string {
  return toApiProblem(error).message;
}

/**
 * Iterative AI paper search: the AI writes OpenAlex queries, judges their results, refines them
 * over a few rounds (the backend caps them), then writes a Markdown feedback.
 */
@Injectable({ providedIn: 'root' })
export class SotaAiSearch {
  private readonly api = inject(ApiClient);

  /**
   * Run the whole AI search.
   *
   * @param target - Description, or library paper list.
   * @param library - Whole library (excluded from results).
   * @param range - Publication days.
   * @param progress - Status updates.
   * @returns Hits of the kept queries, every query run, feedback and warnings.
   * @throws Error when the AI writes no query or OpenAlex rejects every query.
   */
  async run(
    target: AiTarget,
    library: readonly Paper[],
    range: DiscoverRange,
    progress: AiProgress,
  ): Promise<DiscoverOutcome> {
    progress('AI is writing queries…');
    const notes: string[] = [];
    const runs = await this.rounds(target, await this.firstQueries(target), range, progress, notes);
    if (runs.every((run) => run.total === null)) {
      throw new Error('OpenAlex rejected every query written by the AI.');
    }
    const hits = aiSearchHits(runs, library);
    progress('AI is writing its feedback…');
    const report = await this.report(target, runs, hits, notes);
    return { hits, resolved: 0, topics: [], queries: runs, report, notes };
  }

  /**
   * Run rounds until the AI is done (or a refinement fails).
   *
   * @param target - Search context.
   * @param first - Queries of round 1.
   * @param range - Publication days.
   * @param progress - Status updates.
   * @param notes - Warnings, appended.
   * @returns Every query run, discards applied.
   */
  private async rounds(
    target: AiTarget,
    first: readonly string[],
    range: DiscoverRange,
    progress: AiProgress,
    notes: string[],
  ): Promise<AiQueryRun[]> {
    let runs: AiQueryRun[] = [];
    let queries = first;
    for (let round = 1; queries.length > 0; round += 1) {
      progress(`Round ${String(round)}: running ${plural(queries.length, 'query', 'queries')}…`);
      runs = [...runs, ...(await this.runRound(queries, round, runs.length, range))];
      progress(`Round ${String(round)}: AI is judging the results…`);
      const refinement = await this.refine(target, runs, notes);
      runs = discardRuns(runs, refinement.discard);
      queries = refinement.queries;
    }
    return runs;
  }

  /**
   * Run the queries of one round on OpenAlex, in parallel.
   *
   * @param queries - Queries.
   * @param round - Round number.
   * @param offset - Queries run before (numbering).
   * @param range - Publication days.
   * @returns Runs (total null when OpenAlex rejected the query).
   */
  private async runRound(
    queries: readonly string[],
    round: number,
    offset: number,
    range: DiscoverRange,
  ): Promise<AiQueryRun[]> {
    const settled = await Promise.allSettled(queries.map((query) => this.search(query, range)));
    return settled.map((outcome, index) => ({
      number: offset + index + 1,
      round,
      query: queries[index] ?? '',
      total: outcome.status === 'fulfilled' ? outcome.value.total : null,
      hits: outcome.status === 'fulfilled' ? outcome.value.hits : [],
      discarded: false,
    }));
  }

  /**
   * Most relevant OpenAlex works of a period for a full-text query, with the total hit count.
   *
   * @param query - Query.
   * @param range - Publication days.
   * @returns Total and hits.
   */
  private async search(
    query: string,
    range: DiscoverRange,
  ): Promise<{ total: number; hits: SearchHit[] }> {
    const body = asJson(
      await getJson(OPENALEX_URL, {
        filter: rangeFilter(range),
        search: query,
        select: OPENALEX_SELECT,
        'per-page': CANDIDATES_PER_AI_QUERY,
      }),
    );
    const hits = asArray(body['results']).map(openalexToHit);
    const count = asJson(body['meta'])['count'];
    return { total: typeof count === 'number' ? count : hits.length, hits };
  }

  /**
   * Ask the backend AI for the first queries.
   *
   * @param target - Search context.
   * @returns Queries.
   * @throws Error with the backend message.
   */
  private async firstQueries(target: AiTarget): Promise<string[]> {
    try {
      const body = await this.api.post<unknown>(QUERIES_URL, target, { silent: true });
      return asArray(asJson(body)['queries']).filter(
        (query): query is string => typeof query === 'string' && query.trim() !== '',
      );
    } catch (error) {
      throw new Error(`AI search: ${failureMessage(error)}`, { cause: error });
    }
  }

  /**
   * Let the backend AI judge the runs and write the next round (done on failure).
   *
   * @param target - Search context.
   * @param runs - Queries run so far.
   * @param notes - Warnings, appended on failure.
   * @returns Decision.
   */
  private async refine(
    target: AiTarget,
    runs: readonly AiQueryRun[],
    notes: string[],
  ): Promise<AiRefinement> {
    try {
      const body = await this.api.post<unknown>(
        REFINE_URL,
        { ...target, runs: aiRunPayload(runs) },
        { silent: true },
      );
      return parseAiRefinement(body);
    } catch (error) {
      notes.push(`AI refinement stopped: ${failureMessage(error)}`);
      return { done: true, discard: [], queries: [] };
    }
  }

  /**
   * Ask the backend AI for its Markdown feedback (null on failure).
   *
   * @param target - Search context.
   * @param runs - Every query run.
   * @param hits - Kept hits, best first.
   * @param notes - Warnings, appended on failure.
   * @returns Markdown, or null.
   */
  private async report(
    target: AiTarget,
    runs: readonly AiQueryRun[],
    hits: readonly SearchHit[],
    notes: string[],
  ): Promise<string | null> {
    try {
      const body = await this.api.post<unknown>(
        REPORT_URL,
        {
          ...target,
          runs: aiRunPayload(runs),
          found: hits.length,
          papers: sampleTitles(hits, AI_REPORT_PAPERS),
        },
        { silent: true },
      );
      const report = asText(asJson(body)['report']).trim();
      return report === '' ? null : report;
    } catch (error) {
      notes.push(`AI feedback failed: ${failureMessage(error)}`);
      return null;
    }
  }
}
