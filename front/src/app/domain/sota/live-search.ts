import { EMPTY_INFO, type Paper } from './paper';
import { hitKey, type SearchHit, type SearchSource } from './search';
import { asArray, asJson, asText } from './sources';

/** What the AI is told to look for: a free description, or a list of library papers. */
export type LiveContextKind = 'description' | 'papers';

/** Phase of a live search. */
export type LivePhase = 'running' | 'stopped' | 'failed';

/** Kind of a line of the AI column. */
export type LiveStepKind = 'thought' | 'tool' | 'note';

/** State of a tool call. */
export type LiveStepStatus = 'running' | 'ok' | 'failed';

/** One line of the AI column. */
export interface LiveStep {
  readonly id: number;
  readonly kind: LiveStepKind;
  /** Thought text, tool outcome, or note. */
  readonly text: string;
  /** Tool name (tool steps). */
  readonly tool: string;
  readonly status: LiveStepStatus;
  /** What the tool call looks for (query, URL, title). */
  readonly detail: string;
}

/** A paper proposed by the AI. */
export interface LiveProposal {
  readonly id: number;
  readonly title: string;
  readonly reason: string;
  readonly authors: string;
  readonly year: string;
  readonly venue: string;
  readonly doi: string;
  readonly url: string;
  readonly pdfUrl: string;
  readonly abstract: string;
  /** 1 to 5, 0 when not rated. */
  readonly relevance: number;
  /** openalex, arxiv or web. */
  readonly foundWith: string;
}

/** Tokens a search used so far, summed over its model calls. */
export interface LiveTokens {
  /** Prompt tokens (each call resends its context). */
  readonly input: number;
  /** Written tokens, reasoning included. */
  readonly output: number;
}

/** Live state of a search, as the backend pushes it. */
export interface LiveState {
  readonly phase: LivePhase;
  readonly steps: readonly LiveStep[];
  readonly proposals: readonly LiveProposal[];
  readonly error: string;
  readonly tokens: LiveTokens;
  /** Passes finished. */
  readonly passes: number;
}

/** What to start a live search with. */
export interface LiveSearchBody {
  readonly context: string;
  readonly kind: LiveContextKind;
  readonly date_from: string;
  readonly date_to: string;
  readonly use_web: boolean;
  readonly library: readonly LibraryRef[];
  /** What a crashed search did, to continue it. */
  readonly resume?: LiveResume;
}

/** What a crashed search did, as the backend takes it back. */
export interface LiveResume {
  readonly steps: readonly {
    readonly kind: LiveStepKind;
    readonly text: string;
    readonly tool: string;
    readonly status: LiveStepStatus;
    readonly detail: string;
  }[];
  readonly proposals: readonly Record<string, string | number>[];
  readonly passes: number;
  readonly tokens: LiveTokens;
}

/** A library paper, kept out of the proposals. */
export interface LibraryRef {
  readonly title: string;
  readonly doi: string;
}

/** Label of each tool in the AI column. */
export const LIVE_TOOL_LABELS: Readonly<Record<string, string>> = {
  search_papers: 'Searching OpenAlex',
  search_arxiv: 'Searching arXiv',
  web_search: 'Searching the web',
  read_web_page: 'Reading',
  propose_paper: 'Proposing',
};

/** Icon of each tool in the AI column. */
export const LIVE_TOOL_ICONS: Readonly<Record<string, string>> = {
  search_papers: 'pi pi-database',
  search_arxiv: 'pi pi-book',
  web_search: 'pi pi-globe',
  read_web_page: 'pi pi-file',
  propose_paper: 'pi pi-star',
};

const PHASES: readonly LivePhase[] = ['running', 'stopped', 'failed'];
const STEP_KINDS: readonly LiveStepKind[] = ['thought', 'tool', 'note'];
const STEP_STATUSES: readonly LiveStepStatus[] = ['running', 'ok', 'failed'];
/** Sources a proposal can map to. */
const HIT_SOURCES: Readonly<Record<string, SearchSource>> = {
  openalex: 'openalex',
  arxiv: 'arxiv',
};
const DOI_PREFIX = /^(?:https?:\/\/(?:dx\.)?doi\.org\/|doi:)/i;

/**
 * Value of a list, or a fallback when unknown.
 *
 * @param value - Raw value.
 * @param allowed - Known values.
 * @param fallback - Value when unknown.
 * @returns Known value.
 */
function oneOf<T extends string>(value: unknown, allowed: readonly T[], fallback: T): T {
  return allowed.find((item) => item === value) ?? fallback;
}

/**
 * Number of a raw value, 0 when not a number.
 *
 * @param value - Raw value.
 * @returns Number.
 */
function asNumber(value: unknown): number {
  return typeof value === 'number' && Number.isFinite(value) ? value : 0;
}

/**
 * Parse one step.
 *
 * @param raw - Raw step.
 * @returns Step.
 */
function parseStep(raw: unknown): LiveStep {
  const step = asJson(raw);
  return {
    id: asNumber(step['id']),
    kind: oneOf(step['kind'], STEP_KINDS, 'note'),
    text: asText(step['text']),
    tool: asText(step['tool']),
    status: oneOf(step['status'], STEP_STATUSES, 'ok'),
    detail: asText(step['detail']),
  };
}

/**
 * Parse one proposal.
 *
 * @param raw - Raw proposal.
 * @returns Proposal.
 */
function parseProposal(raw: unknown): LiveProposal {
  const item = asJson(raw);
  return {
    id: asNumber(item['id']),
    title: asText(item['title']).trim(),
    reason: asText(item['reason']).trim(),
    authors: asText(item['authors']).trim(),
    year: asText(item['year']).trim(),
    venue: asText(item['venue']).trim(),
    doi: asText(item['doi']).trim().replace(DOI_PREFIX, ''),
    url: asText(item['url']).trim(),
    pdfUrl: asText(item['pdf_url']).trim(),
    abstract: asText(item['abstract']).trim(),
    relevance: asNumber(item['relevance']),
    foundWith: asText(item['found_with']).trim().toLowerCase(),
  };
}

/**
 * Parse a pushed or polled live state.
 *
 * @param raw - Backend JSON.
 * @returns State.
 */
export function parseLiveState(raw: unknown): LiveState {
  const body = asJson(raw);
  return {
    phase: oneOf(body['phase'], PHASES, 'failed'),
    steps: asArray(body['steps']).map(parseStep),
    proposals: asArray(body['proposals'])
      .map(parseProposal)
      .filter((item) => item.title !== ''),
    error: asText(body['error']).trim(),
    tokens: {
      input: asNumber(asJson(body['tokens'])['input']),
      output: asNumber(asJson(body['tokens'])['output']),
    },
    passes: asNumber(body['passes']),
  };
}

/**
 * Search hit of a proposal, to import it like a Discover result.
 *
 * @param proposal - Proposal.
 * @returns Hit.
 */
export function proposalToHit(proposal: LiveProposal): SearchHit {
  const info = {
    ...EMPTY_INFO,
    title: proposal.title,
    authors: proposal.authors,
    year: proposal.year,
    journal: proposal.venue,
    url: proposal.url || (proposal.doi ? `https://doi.org/${proposal.doi}` : ''),
    doi: proposal.doi,
  };
  const source = HIT_SOURCES[proposal.foundWith];
  return {
    key: hitKey(info),
    info,
    abstract: proposal.abstract,
    citedBy: null,
    pdfUrls: proposal.pdfUrl ? [proposal.pdfUrl] : [],
    openAccess: proposal.pdfUrl !== '',
    sources: source === undefined ? [] : [source],
    published: proposal.year,
    reasons: [proposal.reason],
  };
}

/**
 * Titles and DOIs of the library, sent so the AI does not propose them again.
 *
 * @param papers - Library.
 * @returns References.
 */
export function libraryRefs(papers: readonly Paper[]): LibraryRef[] {
  return papers
    .map((paper) => ({ title: paper.info.title.trim(), doi: paper.info.doi.trim() }))
    .filter((ref) => ref.title !== '' || ref.doi !== '');
}

/**
 * Whether a live search can still change.
 *
 * @param phase - Phase.
 * @returns Running.
 */
export function isLive(phase: LivePhase): boolean {
  return phase === 'running';
}

const COMPACT = new Intl.NumberFormat('en', { notation: 'compact', maximumFractionDigits: 1 });

/**
 * Token use of a search, e.g. `12.3K in · 1.2K out`.
 *
 * @param tokens - Token use.
 * @returns Label.
 */
export function tokenLabel(tokens: LiveTokens): string {
  return `${COMPACT.format(tokens.input)} in · ${COMPACT.format(tokens.output)} out`;
}

/**
 * What a crashed search did, to continue it from there.
 *
 * @param state - Last state of the crashed search.
 * @returns Resume payload.
 */
export function resumeOf(state: LiveState): LiveResume {
  return {
    steps: state.steps.map(({ kind, text, tool, status, detail }) => ({
      kind,
      text,
      tool,
      status,
      detail,
    })),
    proposals: state.proposals.map((proposal) => ({
      title: proposal.title,
      reason: proposal.reason,
      authors: proposal.authors,
      year: proposal.year,
      venue: proposal.venue,
      doi: proposal.doi,
      url: proposal.url,
      pdf_url: proposal.pdfUrl,
      abstract: proposal.abstract,
      relevance: proposal.relevance,
      found_with: proposal.foundWith,
    })),
    passes: state.passes,
    tokens: state.tokens,
  };
}

/**
 * Next shown state: a failure that lost the run (backend restarted) keeps what was shown so far.
 *
 * @param previous - State shown now.
 * @param next - State received.
 * @returns State to show.
 */
export function nextLiveState(previous: LiveState | null, next: LiveState): LiveState {
  const lost = next.phase === 'failed' && next.steps.length === 0 && next.proposals.length === 0;
  return lost && previous !== null ? { ...previous, phase: 'failed', error: next.error } : next;
}
