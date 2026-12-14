import { EMPTY_INFO, type Paper } from './paper';
import { connectionsOf, isThemeId } from './relation-map';
import {
  papersMissingFromMap,
  parseSemanticMap,
  type SemanticMap,
  semanticLinks,
  themeNodeId,
  themeNodes,
} from './semantic-map';

/**
 * Build a paper.
 *
 * @param name - File name.
 * @returns Paper.
 */
function makePaper(name: string): Paper {
  return { path: `/shared/${name}.pdf`, info: { ...EMPTY_INFO, title: name } };
}

const MAP: SemanticMap = {
  generatedAt: '2026-12-13T10:00:00+00:00',
  paths: ['/shared/a.pdf', '/shared/b.pdf', '/shared/gone.pdf'],
  themes: [
    { id: 'T1', label: 'MRI', parent: null, description: 'Imaging.' },
    { id: 'T2', label: 'Tractography', parent: 'T1', description: 'Fibers.' },
    { id: 'T3', label: 'Orphan', parent: 'T9', description: '' },
  ],
  papers: [
    { path: '/shared/a.pdf', themes: ['T2', 'T1', 'T9'] },
    { path: '/shared/gone.pdf', themes: ['T1'] },
  ],
};

describe('semantic map', () => {
  it('parses the backend map and drops malformed entries', () => {
    const map = parseSemanticMap({
      generated_at: '2026-12-13',
      paths: ['/a', 3, ''],
      themes: [{ id: 'T1', label: 'MRI', parent: null }, { id: '', label: 'x' }, { id: 'T2' }],
      papers: [
        { path: '/a', themes: ['T1'] },
        { path: '', themes: ['T1'] },
        { path: '/b', themes: [] },
      ],
    });
    expect(map).toEqual({
      generatedAt: '2026-12-13',
      paths: ['/a', '3'],
      themes: [{ id: 'T1', label: 'MRI', parent: null, description: '' }],
      papers: [{ path: '/a', themes: ['T1'] }],
    });
  });

  it('reads no map from null or a map without theme', () => {
    expect(parseSemanticMap(null)).toBeNull();
    expect(parseSemanticMap({ themes: [] })).toBeNull();
  });

  it('lists library papers added since the generation', () => {
    const papers = [makePaper('a'), makePaper('new')];
    expect(papersMissingFromMap(MAP, papers).map((paper) => paper.path)).toEqual([
      '/shared/new.pdf',
    ]);
  });

  it('links library papers to known themes, first theme strongest, and sub-themes to parents', () => {
    const links = semanticLinks(MAP, new Set(['/shared/a.pdf', '/shared/b.pdf']));
    expect(links.map((link) => [link.source, link.target, link.force])).toEqual([
      ['/shared/a.pdf', 'theme:T2', 3],
      ['/shared/a.pdf', 'theme:T1', 2],
      ['theme:T2', 'theme:T1', 2],
    ]);
    expect(links.every((link) => link.kind === 'semantic')).toBe(true);
  });

  it('draws visible themes with their description as tooltip', () => {
    const nodes = themeNodes(MAP, new Map([['theme:T1', 2]]), new Set(['theme:T1', 'theme:T3']));
    expect(nodes.map((node) => [node.id, node.kind, node.title])).toEqual([
      ['theme:T1', 'theme', 'MRI\nImaging.'],
      ['theme:T3', 'theme', 'Orphan'],
    ]);
  });

  it('names theme and paper connections', () => {
    expect(isThemeId(themeNodeId('T1'))).toBe(true);
    const links = semanticLinks(MAP, new Set(['/shared/a.pdf']));
    const titles = new Map([['theme:T1', 'MRI']]);
    expect(connectionsOf('/shared/a.pdf', links, titles).map((item) => item.relation)).toEqual([
      'theme',
      'theme',
    ]);
    expect(connectionsOf('theme:T1', links, titles).map((item) => item.relation)).toEqual([
      'paper',
      'theme',
    ]);
  });
});
