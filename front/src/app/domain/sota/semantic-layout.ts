import { type SemanticAssignment, type SemanticMap, themeNodeId } from './semantic-map';

/** Point in graph coordinates. */
export interface LayoutPoint {
  readonly x: number;
  readonly y: number;
}

/** Cluster of papers sharing a main theme (or the papers the map does not hold). */
export interface ThemeCluster extends LayoutPoint {
  /** Node id of the cluster label. */
  readonly id: string;
  /** Theme id, or null for the papers missing from the map. */
  readonly themeId: string | null;
  readonly label: string;
  readonly color: string;
  readonly radius: number;
  /** Sub-theme (smaller label). */
  readonly nested: boolean;
}

/** Paper position and color (its main theme's). */
export interface PlacedPaper extends LayoutPoint {
  readonly color: string;
  /** Main theme, or null when the map does not hold the paper. */
  readonly themeId: string | null;
}

/** Cluster layout of the semantic map. */
export interface SemanticLayout {
  readonly clusters: readonly ThemeCluster[];
  readonly papers: ReadonlyMap<string, PlacedPaper>;
}

/** Theme colors (distinct hues first, lighter tints after). */
export const THEME_COLORS: readonly string[] = [
  '#1f77b4',
  '#ff7f0e',
  '#2ca02c',
  '#d62728',
  '#9467bd',
  '#8c564b',
  '#e377c2',
  '#17becf',
  '#bcbd22',
  '#aec7e8',
  '#ffbb78',
  '#98df8a',
  '#ff9896',
  '#c5b0d5',
  '#c49c94',
  '#f7b6d2',
];
/** Color of papers missing from the map. */
export const UNMAPPED_COLOR = '#9ca3af';
/** Node id of the "not on the map" label. */
export const UNMAPPED_CLUSTER_ID = 'semantic:unmapped';

/** Distance unit between two paper dots of a cluster. */
const PAPER_SPACING = 26;
/** Space around the outer dots of a cluster. */
const CLUSTER_PADDING = 30;
/** Space between two clusters. */
const CLUSTER_GAP = 60;
/** Sunflower (golden) angle π(3 − √5): spreads dots evenly on a disc. */
const GOLDEN_ANGLE = 2.399963229728653;
/** Offset of the first dot from the center (in slots). */
const HALF_SLOT = 0.5;
const LAYOUT_ITERATIONS = 400;
/** Pull of a shared paper between two theme centers. */
const AFFINITY_PULL = 0.02;
/** Affinity of a sub-theme with its parent (in shared papers). */
const PARENT_AFFINITY = 4;
/** Pull of every center towards the origin. */
const GRAVITY = 0.01;
/** Share of the way a paper moves towards its second theme. */
const BRIDGE_PULL = 0.3;

/** Mutable point of the center layout. */
interface Center {
  x: number;
  y: number;
}

/** Pull between two clusters (indexes in the theme order). */
interface Affinity {
  readonly from: number;
  readonly to: number;
  readonly weight: number;
}

/**
 * Themes in drawing order: each top-level theme followed by its sub-themes.
 *
 * @param map - Map.
 * @returns Themes.
 */
function orderedThemes(map: SemanticMap): SemanticMap['themes'] {
  const known = new Set(map.themes.map((theme) => theme.id));
  const isTop = (parent: string | null): boolean => parent === null || !known.has(parent);
  return map.themes
    .filter((theme) => isTop(theme.parent))
    .flatMap((top) => [top, ...map.themes.filter((theme) => theme.parent === top.id)]);
}

/**
 * Radius of a cluster holding some papers.
 *
 * @param count - Papers.
 * @returns Radius.
 */
function clusterRadius(count: number): number {
  return PAPER_SPACING * Math.sqrt(Math.max(1, count)) + CLUSTER_PADDING;
}

/**
 * Pulls between themes: papers they share, sub-theme → parent.
 *
 * @param themes - Themes in order.
 * @param assignments - Papers on the map.
 * @returns Affinities.
 */
function themeAffinities(
  themes: SemanticMap['themes'],
  assignments: readonly SemanticAssignment[],
): Affinity[] {
  const index = new Map(themes.map((theme, position) => [theme.id, position]));
  const weights = new Map<string, number>();
  const add = (left: number, right: number, weight: number): void => {
    const key = `${String(Math.min(left, right))}:${String(Math.max(left, right))}`;
    weights.set(key, (weights.get(key) ?? 0) + weight);
  };
  for (const assignment of assignments) {
    const positions = assignment.themes.map((id) => index.get(id) ?? -1);
    positions.forEach((left, rank) => {
      positions.slice(rank + 1).forEach((right) => {
        add(left, right, 1);
      });
    });
  }
  themes.forEach((theme, position) => {
    const parent = theme.parent === null ? undefined : index.get(theme.parent);
    if (parent !== undefined) {
      add(position, parent, PARENT_AFFINITY);
    }
  });
  return [...weights].map(([key, weight]) => {
    const [from, to] = key.split(':').map(Number) as [number, number];
    return { from, to, weight };
  });
}

/**
 * Move linked centers towards touching distance (springs), and every center towards the origin.
 *
 * @param centers - Centers (moved in place).
 * @param radii - Cluster radii.
 * @param affinities - Pulls.
 * @param step - Cooling factor (1 → 0).
 */
function attract(
  centers: Center[],
  radii: readonly number[],
  affinities: readonly Affinity[],
  step: number,
): void {
  for (const { from, to, weight } of affinities) {
    const [left, right] = [centers[from], centers[to]];
    if (left === undefined || right === undefined) {
      continue;
    }
    const [dx, dy] = [right.x - left.x, right.y - left.y];
    const distance = Math.hypot(dx, dy) || 1;
    const rest = (radii[from] ?? 0) + (radii[to] ?? 0) + CLUSTER_GAP;
    const pull = (AFFINITY_PULL * weight * (distance - rest) * step) / distance;
    left.x += dx * pull;
    left.y += dy * pull;
    right.x -= dx * pull;
    right.y -= dy * pull;
  }
  for (const center of centers) {
    center.x -= center.x * GRAVITY * step;
    center.y -= center.y * GRAVITY * step;
  }
}

/**
 * Push overlapping clusters apart.
 *
 * @param centers - Centers (moved in place).
 * @param radii - Cluster radii.
 */
function separate(centers: Center[], radii: readonly number[]): void {
  centers.forEach((left, from) => {
    centers.slice(from + 1).forEach((right, offset) => {
      const to = from + 1 + offset;
      const [dx, dy] = [right.x - left.x, right.y - left.y];
      const distance = Math.hypot(dx, dy);
      const overlap = (radii[from] ?? 0) + (radii[to] ?? 0) + CLUSTER_GAP - distance;
      if (overlap <= 0) {
        return;
      }
      // Same spot: split along a fixed direction so the layout stays deterministic.
      const [ux, uy] = distance > 0 ? [dx / distance, dy / distance] : [Math.cos(to), Math.sin(to)];
      left.x -= (ux * overlap) / 2;
      left.y -= (uy * overlap) / 2;
      right.x += (ux * overlap) / 2;
      right.y += (uy * overlap) / 2;
    });
  });
}

/**
 * Cluster centers: linked themes close, no overlap (deterministic).
 *
 * @param radii - Cluster radii.
 * @param affinities - Pulls.
 * @returns Centers.
 */
function placeCenters(radii: readonly number[], affinities: readonly Affinity[]): Center[] {
  const ring = radii.reduce((total, radius) => total + radius + CLUSTER_GAP, 0) / Math.PI;
  const centers = radii.map((_, position) => {
    const angle = (2 * Math.PI * position) / Math.max(1, radii.length);
    return { x: ring * Math.cos(angle), y: ring * Math.sin(angle) };
  });
  for (let iteration = 0; iteration < LAYOUT_ITERATIONS; iteration++) {
    attract(centers, radii, affinities, 1 - iteration / LAYOUT_ITERATIONS);
    separate(centers, radii);
  }
  return centers;
}

/**
 * Spot of the n-th dot of a cluster (sunflower spiral around the center).
 *
 * @param center - Cluster center.
 * @param slot - Dot index.
 * @returns Point.
 */
function sunflower(center: LayoutPoint, slot: number): LayoutPoint {
  const distance = PAPER_SPACING * Math.sqrt(slot + HALF_SLOT);
  const angle = slot * GOLDEN_ANGLE;
  return { x: center.x + distance * Math.cos(angle), y: center.y + distance * Math.sin(angle) };
}

/**
 * Papers of each main theme: single-theme papers first (core of the cluster), bridges outside.
 *
 * @param assignments - Papers on the map.
 * @returns Theme → assignments.
 */
function membersByTheme(
  assignments: readonly SemanticAssignment[],
): Map<string, SemanticAssignment[]> {
  const members = new Map<string, SemanticAssignment[]>();
  const sorted = [...assignments].sort(
    (left, right) =>
      left.themes.length - right.themes.length || left.path.localeCompare(right.path),
  );
  for (const assignment of sorted) {
    const [main] = assignment.themes;
    if (main !== undefined) {
      members.set(main, [...(members.get(main) ?? []), assignment]);
    }
  }
  return members;
}

/**
 * Place the papers of each cluster, those with a second theme leaning towards it.
 *
 * @param clusters - Theme clusters.
 * @param members - Theme → papers.
 * @returns Path → placed paper.
 */
function placeMembers(
  clusters: readonly ThemeCluster[],
  members: ReadonlyMap<string, readonly SemanticAssignment[]>,
): Map<string, PlacedPaper> {
  const byTheme = new Map(clusters.map((cluster) => [cluster.themeId, cluster]));
  const papers = new Map<string, PlacedPaper>();
  for (const cluster of clusters) {
    (members.get(cluster.themeId ?? '') ?? []).forEach((assignment, slot) => {
      const spot = sunflower(cluster, slot);
      const second = byTheme.get(assignment.themes[1] ?? '') ?? cluster;
      papers.set(assignment.path, {
        x: spot.x + (second.x - cluster.x) * BRIDGE_PULL,
        y: spot.y + (second.y - cluster.y) * BRIDGE_PULL,
        color: cluster.color,
        themeId: cluster.themeId,
      });
    });
  }
  return papers;
}

/**
 * Cluster holding the papers the map does not know, under the other clusters.
 *
 * @param clusters - Theme clusters.
 * @param count - Papers missing from the map.
 * @returns Cluster.
 */
function unmappedCluster(clusters: readonly ThemeCluster[], count: number): ThemeCluster {
  const radius = clusterRadius(count);
  const bottom = Math.max(0, ...clusters.map((cluster) => cluster.y + cluster.radius));
  const middle =
    clusters.reduce((total, cluster) => total + cluster.x, 0) / Math.max(1, clusters.length);
  return {
    id: UNMAPPED_CLUSTER_ID,
    themeId: null,
    label: `Not on the map (${String(count)})`,
    color: UNMAPPED_COLOR,
    radius,
    nested: false,
    x: middle,
    y: bottom + CLUSTER_GAP + radius,
  };
}

/**
 * Lay the papers out as theme clusters: one colored disc per main theme, themes sharing papers
 * side by side, papers with a second theme leaning towards it, unknown papers grey apart.
 *
 * @param map - Map.
 * @param paths - Library paths (papers removed since are left out, new ones land in the grey cluster).
 * @returns Layout.
 */
export function semanticLayout(map: SemanticMap, paths: readonly string[]): SemanticLayout {
  const themes = orderedThemes(map);
  const known = new Set(themes.map((theme) => theme.id));
  const library = new Set(paths);
  const assignments = map.papers
    .filter((assignment) => library.has(assignment.path))
    .map((assignment) => ({
      ...assignment,
      themes: assignment.themes.filter((id) => known.has(id)),
    }))
    .filter((assignment) => assignment.themes.length > 0);
  const members = membersByTheme(assignments);
  const radii = themes.map((theme) => clusterRadius(members.get(theme.id)?.length ?? 0));
  const centers = placeCenters(radii, themeAffinities(themes, assignments));
  const clusters = themes.map((theme, position): ThemeCluster => ({
    id: themeNodeId(theme.id),
    themeId: theme.id,
    label: theme.label,
    color: THEME_COLORS[position % THEME_COLORS.length] ?? UNMAPPED_COLOR,
    radius: radii[position] ?? 0,
    nested: theme.parent !== null && known.has(theme.parent),
    x: centers[position]?.x ?? 0,
    y: centers[position]?.y ?? 0,
  }));
  const papers = placeMembers(clusters, members);
  const unmapped = paths.filter((path) => !papers.has(path));
  if (unmapped.length === 0) {
    return { clusters, papers };
  }
  const grey = unmappedCluster(clusters, unmapped.length);
  unmapped.forEach((path, slot) => {
    papers.set(path, { ...sunflower(grey, slot), color: UNMAPPED_COLOR, themeId: null });
  });
  return { clusters: [...clusters, grey], papers };
}

/**
 * Clusters to draw: visible themes, and the grey cluster while one of its papers is visible.
 *
 * @param layout - Layout.
 * @param visible - Visible node ids.
 * @returns Clusters.
 */
export function visibleClusters(
  layout: SemanticLayout,
  visible: ReadonlySet<string>,
): ThemeCluster[] {
  const unmappedShown = [...layout.papers].some(
    ([path, paper]) => paper.themeId === null && visible.has(path),
  );
  return layout.clusters.filter((cluster) =>
    cluster.themeId === null ? unmappedShown : visible.has(cluster.id),
  );
}
