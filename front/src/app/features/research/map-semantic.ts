import { computed, inject, Injectable, resource, signal } from '@angular/core';
import { type Paper, parseSemanticMap } from '@domain/sota';
import { ApiClient, backendUrl } from '../../core/api/api-client';
import { toApiProblem } from '../../core/api/api-error';
import { JobsStore } from '../../core/jobs/jobs.store';

/** Job kind of the semantic map generation. */
export const SEMANTIC_MAP_KIND = 'sota-semantic-map';
const MAP_URL = backendUrl('/research/semantic-map');
/** Longest title and year sent (the backend limits). */
const MAX_TITLE_CHARS = 500;
const MAX_YEAR_CHARS = 10;

/** Semantic map of the library: stored AI themes, regenerated only on request (background job). */
@Injectable({ providedIn: 'root' })
export class MapSemantic {
  private readonly api = inject(ApiClient);
  private readonly jobs = inject(JobsStore);

  /** Bumped after a generation (reloads the stored map). */
  private readonly version = signal(0);

  /** Stored map (null when never generated). */
  readonly map = resource({
    params: () => this.version(),
    loader: async () => parseSemanticMap(await this.api.get<unknown>(MAP_URL, { silent: true })),
  });

  /** Whether a generation runs. */
  readonly running = computed(() =>
    this.jobs
      .operations()
      .some((operation) => operation.kind === SEMANTIC_MAP_KIND && operation.status === 'running'),
  );

  /**
   * Let the AI build the map of every paper (replaces the stored one). Ignored while one runs.
   *
   * @param papers - Library papers.
   */
  generate(papers: readonly Paper[]): void {
    if (this.running()) {
      return;
    }
    this.jobs.track(
      SEMANTIC_MAP_KIND,
      `Semantic map of ${String(papers.length)} paper(s)`,
      async () => {
        const body = await this.request(papers);
        this.version.update((value) => value + 1);
        const map = parseSemanticMap(body);
        const placed = map?.papers.length ?? 0;
        return `${String(map?.themes.length ?? 0)} theme(s), ${String(placed)} / ${String(papers.length)} paper(s) placed.`;
      },
    );
  }

  /**
   * Ask the backend for a new map.
   *
   * @param papers - Library papers.
   * @returns Backend answer.
   * @throws Error with the backend message.
   */
  private async request(papers: readonly Paper[]): Promise<unknown> {
    const body = {
      papers: papers.map((paper) => ({
        path: paper.path,
        title: paper.info.title.trim().slice(0, MAX_TITLE_CHARS),
        year: paper.info.year.trim().slice(0, MAX_YEAR_CHARS),
      })),
    };
    try {
      return await this.api.post<unknown>(MAP_URL, body, { silent: true });
    } catch (error) {
      throw new Error(`Semantic map: ${toApiProblem(error).message}`, { cause: error });
    }
  }
}
