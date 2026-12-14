import { computed, inject, Injectable, linkedSignal, signal } from '@angular/core';
import {
  aiPaperContext,
  defaultDiscoverRequest,
  type DiscoverRequest,
  discoverRange,
  findInLibrary,
  isLive,
  isTextScope,
  libraryRefs,
  nextLiveState,
  type LiveContextKind,
  type LiveSearchBody,
  type LiveState,
  type Paper,
  proposalToHit,
  resumeOf,
  type SearchHit,
  seedPapers,
} from '@domain/sota';
import { SettingsStore } from '../../core/settings/settings.store';
import { type LiveUnsubscribe, SotaLiveSearch } from '../../core/sota/sota-live-search';
import { TelemetryService } from '../../core/telemetry/telemetry.service';
import { ResearchStore } from './research.store';
import { SearchStore } from './search.store';

/** What the AI is given, or why it cannot start. */
type LiveContext =
  | { readonly ok: true; readonly context: string; readonly kind: LiveContextKind }
  | { readonly ok: false; readonly reason: string };

/** A proposal with its hit (for import) and its library paper, if already there. */
export interface ShownProposal {
  readonly id: number;
  readonly relevance: number;
  readonly foundWith: string;
  readonly hit: SearchHit;
  readonly paper: Paper | null;
}

/** Live AI paper search tab: the AI reasons on the left, its proposals pop up on the right. */
@Injectable({ providedIn: 'root' })
export class AiSearchStore {
  private readonly live = inject(SotaLiveSearch);
  private readonly settings = inject(SettingsStore);
  private readonly research = inject(ResearchStore);
  private readonly searchStore = inject(SearchStore);
  private readonly telemetry = inject(TelemetryService);
  private unsubscribe: LiveUnsubscribe | null = null;
  /** The panel is gone: a search whose start was in flight is stopped as soon as it starts. */
  private readonly detached = signal(false);

  /** "Based on" and period of the search (reset when the default selections change). */
  readonly request = linkedSignal<DiscoverRequest>(() =>
    defaultDiscoverRequest(
      this.settings.get('research_default_scope'),
      this.settings.get('research_default_period'),
    ),
  );
  /** Let the AI search the web, not only OpenAlex and arXiv. */
  readonly useWeb = signal(true);
  /** Subject written in Settings → Research. */
  readonly subject = computed(() => this.settings.get('research_subject').trim());
  /** Run followed now (null before the first search). */
  readonly runId = signal<string | null>(null);
  /** Last state of the run. */
  readonly state = signal<LiveState | null>(null);
  /** Error before the run could start. */
  readonly startError = signal<string | null>(null);
  /** A run is starting (request sent). */
  readonly starting = signal(false);
  /** Settings of the last search started (what Continue reuses). */
  private readonly lastBody = signal<LiveSearchBody | null>(null);
  /** The last search ended (stopped or crashed): it can be continued where it stopped. */
  readonly canContinue = computed(() => {
    const state = this.state();
    return state !== null && !isLive(state.phase) && !this.starting() && this.lastBody() !== null;
  });
  /** The form is locked: a search runs, or an ended one waits to be continued or cleared. */
  readonly locked = computed(() => this.running() || this.canContinue());
  /** The run can still change. */
  readonly running = computed(() => {
    const state = this.state();
    return this.starting() || (state !== null && isLive(state.phase));
  });
  /** Proposals, newest first, with their import hit. */
  readonly proposals = computed<ShownProposal[]>(() => {
    const papers = this.research.papers();
    return [...(this.state()?.proposals ?? [])].reverse().map((proposal) => {
      const hit = proposalToHit(proposal);
      return {
        id: proposal.id,
        relevance: proposal.relevance,
        foundWith: proposal.foundWith,
        hit,
        paper: findInLibrary(hit, papers),
      };
    });
  });
  /** Keys of proposals the user clicked a link or button of (highlighted to find them back). */
  readonly visited = signal<ReadonlySet<string>>(new Set());
  /** Import state per hit key (shared with Discover). */
  readonly imports = this.searchStore.imports;

  /**
   * Update the "Based on" and period selection.
   *
   * @param patch - Changed settings.
   */
  setRequest(patch: Partial<DiscoverRequest>): void {
    this.request.update((current) => ({ ...current, ...patch }));
  }

  /** Start a new search from the form (any running one is stopped). */
  async start(): Promise<void> {
    const context = this.context();
    this.startError.set(context.ok ? null : context.reason);
    if (!context.ok || this.starting()) {
      return;
    }
    await this.stop();
    this.state.set(null);
    this.visited.set(new Set());
    const range = discoverRange(this.request(), new Date());
    const body: LiveSearchBody = {
      context: context.context,
      kind: context.kind,
      date_from: range.from,
      date_to: range.to,
      use_web: this.useWeb(),
      library: libraryRefs(this.research.papers()),
    };
    this.lastBody.set(body);
    this.telemetry.track('research_discoveries');
    await this.launch(body);
  }

  /** Continue an ended search where it stopped, with the same settings. */
  async continue(): Promise<void> {
    const body = this.lastBody();
    const state = this.state();
    if (!this.canContinue() || body === null || state === null) {
      return;
    }
    this.startError.set(null);
    await this.launch({ ...body, resume: resumeOf(state) });
  }

  /**
   * Start a run on the backend and follow it.
   *
   * @param body - What to look for (and what a crashed run did, to continue it).
   */
  private async launch(body: LiveSearchBody): Promise<void> {
    this.unsubscribe?.();
    this.unsubscribe = null;
    this.detached.set(false);
    this.starting.set(true);
    try {
      const runId = await this.live.start(body);
      this.runId.set(runId);
      if (this.detached()) {
        await this.stop();
      }
      this.unsubscribe = this.live.follow(runId, (state) => {
        this.state.update((previous) => nextLiveState(previous, state));
      });
    } catch (error) {
      this.startError.set(error instanceof Error ? error.message : String(error));
    } finally {
      this.starting.set(false);
    }
  }

  /** Stop the running search (it searches until stopped; keeps what it found). */
  async stop(): Promise<void> {
    const runId = this.runId();
    const state = this.state();
    if (runId === null || (state !== null && !isLive(state.phase))) {
      return;
    }
    await this.live.stop(runId).catch(() => undefined);
  }

  /** The panel went away (other tab or page): stop the search, even one still starting. */
  async detach(): Promise<void> {
    this.detached.set(true);
    await this.stop();
  }

  /** Stop the running search while the page closes or reloads. */
  stopOnUnload(): void {
    const runId = this.runId();
    if (runId !== null && this.running()) {
      this.live.stopOnUnload(runId);
    }
  }

  /**
   * Import a proposal into the library (PDF downloaded, or picked by the user).
   *
   * @param hit - Proposal hit.
   * @param file - PDF picked by the user, or null to download it.
   */
  importHit(hit: SearchHit, file: File | null = null): void {
    this.searchStore.importHit(hit, file);
  }

  /**
   * Remember that the user clicked a link or button of a proposal.
   *
   * @param key - Hit key of the proposal.
   */
  markVisited(key: string): void {
    if (!this.visited().has(key)) {
      this.visited.update((current) => new Set(current).add(key));
    }
  }

  /** Forget the shown run (stopped first when running). */
  async clear(): Promise<void> {
    await this.stop();
    this.unsubscribe?.();
    this.unsubscribe = null;
    this.runId.set(null);
    this.state.set(null);
    this.lastBody.set(null);
    this.startError.set(null);
    this.visited.set(new Set());
  }

  /**
   * What the AI is given for the current "Based on" selection.
   *
   * @returns Context, or why it cannot start.
   */
  private context(): LiveContext {
    const request = this.request();
    if (isTextScope(request.scope)) {
      const text = request.scope === 'subject' ? this.subject() : request.custom.trim();
      if (text === '') {
        return {
          ok: false,
          reason:
            request.scope === 'subject'
              ? 'Write your subject in Settings → Research first.'
              : 'Describe what to look for first.',
        };
      }
      return { ok: true, context: text, kind: 'description' };
    }
    const seeds = seedPapers(this.research.papers(), request.scope, new Date());
    const context = aiPaperContext(seeds);
    if (context === '') {
      return {
        ok: false,
        reason:
          seeds.length === 0
            ? 'No library paper matches this selection.'
            : 'None of these papers has a title yet (Library → Find info).',
      };
    }
    return { ok: true, context, kind: 'papers' };
  }
}
