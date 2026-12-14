import type { GraphEdge, GraphHalo, GraphNode } from '../../shared/ui/graph.component';
import {
  MAX_AI_FORCE,
  type GraphLink,
  type MapNode,
  type SemanticLayout,
  type ThemeCluster,
} from '@domain/sota';

/** Node colors (semantic, readable in both themes). */
export const NODE_COLORS: Readonly<Record<MapNode['kind'], string>> = {
  library: '#2e9e5b',
  focus: '#d9480f',
  external: '#8a9bb5',
  theme: '#7700a7',
};

/** Theme label color (on the theme box). */
const THEME_FONT_COLOR = '#ffffff';
/** Semantic map: paper dot, focused paper dot, theme and sub-theme label sizes. */
const PAPER_DOT_SIZE = 7;
const FOCUS_DOT_SIZE = 14;
const THEME_LABEL_SIZE = 18;
const SUB_THEME_LABEL_SIZE = 14;
/** Outline around theme labels, so they read over the dots. */
const LABEL_OUTLINE_WIDTH = 5;

/** Label colors of the semantic map. */
export interface LabelStyle {
  readonly color: string;
  /** Graph background (label outline). */
  readonly outline: string;
}

/**
 * vis-network nodes.
 *
 * @param nodes - Map nodes.
 * @param fontColor - Label color.
 * @returns Graph nodes.
 */
export function toGraphNodes(nodes: readonly MapNode[], fontColor: string): GraphNode[] {
  return nodes.map((node) => ({
    id: node.id,
    label: node.label,
    title: node.title,
    size: node.size,
    shape: node.kind === 'theme' ? 'box' : 'dot',
    color: NODE_COLORS[node.kind],
    font: { color: node.kind === 'theme' ? THEME_FONT_COLOR : fontColor },
    ...(node.level === undefined ? {} : { level: node.level }),
  }));
}

/**
 * vis-network edges (AI width reflects strength, semantic width reflects theme rank).
 *
 * @param links - Links.
 * @returns Graph edges.
 */
export function toGraphEdges(links: readonly GraphLink[]): GraphEdge[] {
  return links.map((link, index) => ({
    id: `${String(index)}:${link.source}>${link.target}`,
    from: link.source,
    to: link.target,
    ...edgeStyle(link),
  }));
}

/**
 * Width, arrows and tooltip of an edge.
 *
 * @param link - Link.
 * @returns Edge style.
 */
function edgeStyle(link: GraphLink): Partial<GraphEdge> {
  switch (link.kind) {
    case 'ai':
      return {
        width: 1 + link.force,
        arrows: { to: { enabled: false } },
        title: `Strength ${link.force.toFixed(1)} / ${MAX_AI_FORCE.toFixed(0)} — ${link.comment}`,
      };
    case 'semantic':
      return {
        width: link.force,
        arrows: { to: { enabled: false } },
        ...(link.comment === '' ? {} : { title: link.comment }),
      };
    case 'citations':
      return { title: 'cites' };
  }
}

/**
 * Dot of a paper on the semantic map (nothing when the layout misses it).
 *
 * @param node - Paper node.
 * @param layout - Cluster layout.
 * @param style - Label colors.
 * @returns Zero or one graph node.
 */
function paperDot(node: MapNode, layout: SemanticLayout, style: LabelStyle): GraphNode[] {
  const placed = layout.papers.get(node.id);
  if (placed === undefined) {
    return [];
  }
  const isFocus = node.kind === 'focus';
  const color = isFocus ? NODE_COLORS.focus : placed.color;
  return [
    {
      id: node.id,
      label: isFocus ? node.label : '',
      title: node.title,
      x: placed.x,
      y: placed.y,
      shape: 'dot',
      size: isFocus ? FOCUS_DOT_SIZE : PAPER_DOT_SIZE,
      color: {
        background: color,
        border: color,
        highlight: { background: color, border: style.color },
      },
      font: { color: style.color },
    },
  ];
}

/**
 * Semantic map nodes: papers as dots placed and colored by their main theme, themes as labels.
 *
 * @param papers - Paper nodes to draw.
 * @param clusters - Clusters to label.
 * @param layout - Cluster layout.
 * @param style - Label colors.
 * @returns Graph nodes.
 */
export function toSemanticNodes(
  papers: readonly MapNode[],
  clusters: readonly ThemeCluster[],
  layout: SemanticLayout,
  style: LabelStyle,
): GraphNode[] {
  const dots = papers.flatMap((node) => paperDot(node, layout, style));
  const labels = clusters.map((cluster): GraphNode => ({
    id: cluster.id,
    label: cluster.label,
    title: cluster.label,
    x: cluster.x,
    y: cluster.y,
    shape: 'text',
    font: {
      color: style.color,
      size: cluster.nested ? SUB_THEME_LABEL_SIZE : THEME_LABEL_SIZE,
      strokeWidth: LABEL_OUTLINE_WIDTH,
      strokeColor: style.outline,
    },
  }));
  return [...dots, ...labels];
}

/**
 * Cluster backdrops of the semantic map.
 *
 * @param clusters - Clusters drawn.
 * @returns Halos.
 */
export function toHalos(clusters: readonly ThemeCluster[]): GraphHalo[] {
  return clusters.map(({ x, y, radius, color }) => ({ x, y, radius, color }));
}
