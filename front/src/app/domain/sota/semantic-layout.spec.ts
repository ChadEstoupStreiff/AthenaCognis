import {
  type SemanticLayout,
  semanticLayout,
  THEME_COLORS,
  UNMAPPED_CLUSTER_ID,
  UNMAPPED_COLOR,
  visibleClusters,
} from './semantic-layout';
import { type SemanticMap, themeNodeId } from './semantic-map';

const MAP: SemanticMap = {
  generatedAt: '2026-12-13T10:00:00+00:00',
  paths: ['/a', '/b', '/c', '/d', '/e', '/gone'],
  themes: [
    { id: 'T1', label: 'MRI', parent: null, description: '' },
    { id: 'T2', label: 'Tractography', parent: 'T1', description: '' },
    { id: 'T3', label: 'Genetics', parent: null, description: '' },
  ],
  papers: [
    { path: '/a', themes: ['T1'] },
    { path: '/b', themes: ['T1'] },
    { path: '/c', themes: ['T2', 'T1'] },
    { path: '/d', themes: ['T3'] },
    { path: '/e', themes: ['T3', 'T9'] },
    { path: '/gone', themes: ['T1'] },
  ],
};

/**
 * Distance between two points of a layout.
 *
 * @param layout - Layout.
 * @param left - Path or cluster id.
 * @param right - Path or cluster id.
 * @returns Distance.
 */
function gap(layout: SemanticLayout, left: string, right: string): number {
  const point = (id: string): { x: number; y: number } =>
    layout.papers.get(id) ?? layout.clusters.find((cluster) => cluster.id === id) ?? { x: 0, y: 0 };
  const [a, b] = [point(left), point(right)];
  return Math.hypot(a.x - b.x, a.y - b.y);
}

/** Room left between two linked clusters. */
const NEAR = 100;

describe('semantic layout', () => {
  const layout = semanticLayout(MAP, ['/a', '/b', '/c', '/d', '/e', '/new']);

  it('colors each paper by its main theme and skips removed papers', () => {
    const cluster = (id: string): string =>
      layout.clusters.find((item) => item.themeId === id)?.color ?? '';
    expect(layout.papers.get('/a')?.color).toBe(cluster('T1'));
    expect(layout.papers.get('/c')?.color).toBe(cluster('T2'));
    expect(layout.papers.get('/e')?.themeId).toBe('T3');
    expect(layout.papers.has('/gone')).toBe(false);
    expect(new Set(layout.clusters.map((item) => item.color)).size).toBe(layout.clusters.length);
    expect(THEME_COLORS).toContain(cluster('T3'));
  });

  it('keeps clusters apart and nests sub-themes', () => {
    const themes = layout.clusters.filter((cluster) => cluster.themeId !== null);
    for (const [index, left] of themes.entries()) {
      for (const right of themes.slice(index + 1)) {
        expect(gap(layout, left.id, right.id)).toBeGreaterThanOrEqual(
          left.radius + right.radius - 1,
        );
      }
    }
    expect(themes.find((cluster) => cluster.themeId === 'T2')?.nested).toBe(true);
    expect(themes.find((cluster) => cluster.themeId === 'T1')?.nested).toBe(false);
  });

  it('draws a sub-theme next to its parent', () => {
    const radius = (id: string): number =>
      layout.clusters.find((cluster) => cluster.themeId === id)?.radius ?? 0;
    expect(gap(layout, themeNodeId('T1'), themeNodeId('T2'))).toBeLessThan(
      radius('T1') + radius('T2') + NEAR,
    );
  });

  it('leans a paper with a second theme towards it', () => {
    const parent = layout.clusters.find((cluster) => cluster.themeId === 'T1');
    const own = layout.clusters.find((cluster) => cluster.themeId === 'T2');
    const paper = layout.papers.get('/c');
    const toParent = (point: { x: number; y: number } | undefined): number =>
      Math.hypot((point?.x ?? 0) - (parent?.x ?? 0), (point?.y ?? 0) - (parent?.y ?? 0));
    expect(toParent(paper)).toBeLessThan(toParent(own));
  });

  it('puts papers missing from the map in a grey cluster below', () => {
    const grey = layout.clusters.find((cluster) => cluster.id === UNMAPPED_CLUSTER_ID);
    expect(grey?.label).toBe('Not on the map (1)');
    expect(layout.papers.get('/new')?.color).toBe(UNMAPPED_COLOR);
    const lowest = Math.max(
      ...layout.clusters
        .filter((cluster) => cluster.themeId !== null)
        .map((cluster) => cluster.y + cluster.radius),
    );
    expect((grey?.y ?? 0) - (grey?.radius ?? 0)).toBeGreaterThan(lowest);
  });

  it('is deterministic', () => {
    const again = semanticLayout(MAP, ['/a', '/b', '/c', '/d', '/e', '/new']);
    expect([...again.papers]).toEqual([...layout.papers]);
  });

  it('shows only visible clusters', () => {
    expect(
      visibleClusters(layout, new Set([themeNodeId('T3'), '/d'])).map((cluster) => cluster.id),
    ).toEqual([themeNodeId('T3')]);
    expect(visibleClusters(layout, new Set(['/new'])).map((cluster) => cluster.id)).toEqual([
      UNMAPPED_CLUSTER_ID,
    ]);
  });

  it('needs no grey cluster when the map holds every paper', () => {
    const full = semanticLayout(MAP, ['/a', '/d']);
    expect(full.clusters.some((cluster) => cluster.themeId === null)).toBe(false);
  });
});
