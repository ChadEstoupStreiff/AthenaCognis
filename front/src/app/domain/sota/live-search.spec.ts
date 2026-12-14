import {
  libraryRefs,
  nextLiveState,
  parseLiveState,
  proposalToHit,
  resumeOf,
  tokenLabel,
} from './live-search';
import { EMPTY_INFO, type Paper } from './paper';

const RAW_PROPOSAL = {
  id: 1,
  title: ' Ex vivo MRI ',
  reason: 'Same tissue',
  authors: 'A. One',
  year: '2025',
  venue: 'NeuroImage',
  doi: 'https://doi.org/10.1/ABC',
  url: '',
  pdf_url: 'https://x.org/a.pdf',
  abstract: 'We image.',
  relevance: 4,
  found_with: 'OpenAlex',
};

describe('live search', () => {
  it('parses a pushed state, defaulting unknown values', () => {
    const state = parseLiveState({
      phase: 'running',
      steps: [
        { id: 1, kind: 'thought', text: 'Looking' },
        { id: 2, kind: 'tool', tool: 'search_arxiv', status: 'running', detail: 'MRI' },
        { id: 3, kind: 'weird', status: 'weird' },
      ],
      proposals: [RAW_PROPOSAL, { title: '' }],
      error: '',
      tokens: { input: 12345, output: 980 },
    });
    expect(state.phase).toBe('running');
    expect(state.steps.map((step) => step.kind)).toEqual(['thought', 'tool', 'note']);
    expect(state.steps[2]?.status).toBe('ok');
    expect(state.proposals).toHaveLength(1);
    expect(state.proposals[0]?.doi).toBe('10.1/ABC');
    expect(state.proposals[0]?.foundWith).toBe('openalex');
    expect(tokenLabel(state.tokens)).toBe('12.3K in · 980 out');
  });

  it('treats an unreadable state as failed', () => {
    expect(parseLiveState(null).phase).toBe('failed');
    expect(parseLiveState(null).tokens).toEqual({ input: 0, output: 0 });
  });

  it('turns a proposal into an importable hit', () => {
    const proposal = parseLiveState({ proposals: [RAW_PROPOSAL] }).proposals[0];
    expect(proposal).toBeDefined();
    if (proposal === undefined) {
      return;
    }
    const hit = proposalToHit(proposal);
    expect(hit.key).toBe('doi:10.1/abc');
    expect(hit.info.url).toBe('https://doi.org/10.1/ABC');
    expect(hit.info.journal).toBe('NeuroImage');
    expect(hit.pdfUrls).toEqual(['https://x.org/a.pdf']);
    expect(hit.sources).toEqual(['openalex']);
    expect(hit.reasons).toEqual(['Same tissue']);
    expect(proposalToHit({ ...proposal, foundWith: 'web', pdfUrl: '' }).sources).toEqual([]);
  });

  it('lists library titles and DOIs, skipping empty papers', () => {
    const papers: Paper[] = [
      { path: '/a.pdf', info: { ...EMPTY_INFO, title: ' A ', doi: '10.1/a' } },
      { path: '/b.pdf', info: EMPTY_INFO },
    ];
    expect(libraryRefs(papers)).toEqual([{ title: 'A', doi: '10.1/a' }]);
  });

  it('builds the resume payload of a crashed search', () => {
    const state = parseLiveState({
      phase: 'failed',
      steps: [{ id: 4, kind: 'tool', tool: 'search_arxiv', status: 'running', detail: 'MRI' }],
      proposals: [RAW_PROPOSAL],
      passes: 2,
      tokens: { input: 50, output: 5 },
    });
    const resume = resumeOf(state);
    expect(resume.steps).toEqual([
      { kind: 'tool', text: '', tool: 'search_arxiv', status: 'running', detail: 'MRI' },
    ]);
    expect(resume.proposals[0]).toMatchObject({
      title: 'Ex vivo MRI',
      doi: '10.1/ABC',
      pdf_url: 'https://x.org/a.pdf',
      found_with: 'openalex',
    });
    expect(resume.passes).toBe(2);
    expect(resume.tokens).toEqual({ input: 50, output: 5 });
  });

  it('keeps the shown progress when the backend lost the run', () => {
    const shown = parseLiveState({ phase: 'running', proposals: [RAW_PROPOSAL], passes: 1 });
    const lost = { ...parseLiveState({}), error: 'This AI search is not known anymore.' };
    const next = nextLiveState(shown, lost);
    expect(next.phase).toBe('failed');
    expect(next.proposals).toHaveLength(1);
    expect(next.error).toBe('This AI search is not known anymore.');
    const crashed = parseLiveState({
      phase: 'failed',
      error: 'boom',
      steps: [{ id: 1, kind: 'note' }],
    });
    expect(nextLiveState(shown, crashed)).toBe(crashed);
  });
});
