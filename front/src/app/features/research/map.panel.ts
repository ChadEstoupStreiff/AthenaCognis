import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  resource,
  signal,
} from '@angular/core';
import { DatePipe } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { ConfirmationService } from 'primeng/api';
import { ButtonModule } from 'primeng/button';
import { InputNumberModule } from 'primeng/inputnumber';
import { SelectModule } from 'primeng/select';
import { SelectButtonModule } from 'primeng/selectbutton';
import { SliderModule } from 'primeng/slider';
import { ToggleSwitchModule } from 'primeng/toggleswitch';
import type { Options } from 'vis-network/standalone';
import {
  aiGraphLinks,
  type CitationRecord,
  type Connection,
  citationEdges,
  citationLinks,
  connectionsOf,
  degreesOf,
  displayTitle,
  type ExternalWork,
  type GraphLink,
  MAX_AI_FORCE,
  MAX_MAP_PAPERS,
  type MapMode,
  type MapView,
  MIN_MAP_PAPERS,
  mapNodes,
  type Paper,
  paperLabel,
  papersMissingFromMap,
  type SemanticTheme,
  semanticLayout,
  semanticLinks,
  sharedReferences,
  themeNodeId,
  themeNodes,
  visibleClusters,
  visibleNodes,
} from '@domain/sota';
import { SotaOnline } from '../../core/sota/sota-online';
import { SotaStorage } from '../../core/sota/sota-storage';
import { ThemeService } from '../../core/theme/theme.service';
import { FillHeightDirective } from '../../shared/ui/fill-height.directive';
import { GraphComponent } from '../../shared/ui/graph.component';
import { toGraphEdges, toGraphNodes, toHalos, toSemanticNodes } from './map-model';
import { MapRelations } from './map-relations';
import { MapSemantic } from './map-semantic';
import { PeekService } from '../../core/files/peek.service';
import { ResearchStore } from './research.store';
import { MarkdownViewComponent } from '../../shared/ui/markdown-view.component';

/** Details pane content. */
export type DetailsView =
  | {
      readonly kind: 'paper';
      readonly paper: Paper;
      readonly record: CitationRecord | null;
      readonly connections: readonly Connection[];
    }
  | {
      readonly kind: 'external';
      readonly work: ExternalWork;
      readonly connections: readonly Connection[];
    }
  | {
      readonly kind: 'theme';
      readonly theme: SemanticTheme;
      readonly connections: readonly Connection[];
    };

const MAX_SHARED_REFERENCES = 40;
const LEVEL_SEPARATION = 220;
const NODE_SPACING = 110;
/** Force layout: stronger repulsion + longer springs = more space between papers. */
const GRAVITATIONAL_CONSTANT = -9000;
const SPRING_LENGTH = 220;
const AVOID_OVERLAP = 0.6;
/** Settling: hidden iterations before showing, high damping + stop speed = no lingering wiggle. */
const STABILIZATION_ITERATIONS = 1000;
const DAMPING = 0.4;
const MIN_VELOCITY = 1.5;
/** Label colors (text, graph background) per theme. */
const DARK_LABELS = { color: '#e5e5e5', outline: '#27272a' };
const LIGHT_LABELS = { color: '#1f2937', outline: '#f4f4f5' };

/** Citation & relation map of the library. */
@Component({
  selector: 'ac-research-map',
  imports: [
    DatePipe,
    FormsModule,
    ButtonModule,
    InputNumberModule,
    SelectModule,
    SelectButtonModule,
    SliderModule,
    ToggleSwitchModule,
    FillHeightDirective,
    GraphComponent,
    MarkdownViewComponent,
  ],
  templateUrl: './map.panel.html',
  styleUrl: './map.panel.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class MapPanelComponent {
  private readonly storage = inject(SotaStorage);
  private readonly online = inject(SotaOnline);
  private readonly theme = inject(ThemeService);
  protected readonly store = inject(ResearchStore);
  protected readonly peek = inject(PeekService);
  protected readonly relations = inject(MapRelations);
  protected readonly semantic = inject(MapSemantic);
  private readonly confirm = inject(ConfirmationService);

  protected readonly modes: { value: MapMode; label: string }[] = [
    { value: 'citations', label: 'Citations' },
    { value: 'ai', label: 'AI relations' },
    { value: 'semantic', label: 'Semantic' },
  ];
  protected readonly minMapPapers = MIN_MAP_PAPERS;
  protected readonly maxMapPapers = MAX_MAP_PAPERS;
  protected readonly mode = signal<MapMode>('citations');
  /** Chosen focus paper (ignored once it leaves the library). */
  protected readonly focusPath = signal<string | null>(null);
  protected readonly focus = computed(() => {
    const path = this.focusPath();
    if (path === null) {
      return null;
    }
    const known =
      this.store.papers().some((paper) => paper.path === path) || this.extraIds().includes(path);
    return known ? path : null;
  });
  protected readonly themeId = themeNodeId;
  protected readonly depth = signal(1);
  protected readonly timeline = signal(false);
  protected readonly hideUnconnected = signal(false);
  protected readonly showShared = signal(true);
  protected readonly minCiting = signal(2);
  protected readonly minForce = signal(1);
  protected readonly clicked = signal<string | null>(null);
  protected readonly maxForce = MAX_AI_FORCE;

  protected readonly paperOptions = computed(() =>
    this.store.papers().map((paper) => ({
      value: paper.path,
      label: `${paperLabel(paper)} — ${displayTitle(paper)}`,
    })),
  );
  protected readonly view = computed<MapView>(() => ({
    mode: this.mode(),
    focus: this.focus(),
    depth: this.depth(),
    timeline: this.mode() !== 'semantic' && this.timeline(),
    hideUnconnected: this.hideUnconnected(),
  }));
  protected readonly missing = computed(() =>
    this.store.papers().filter((paper) => !this.store.records().has(paper.path)),
  );
  protected readonly aiSources = computed(() =>
    this.store.selection().length > 0 ? this.store.selection() : this.store.papers(),
  );

  private readonly recordsLoad = resource({
    params: () => this.store.papers().map((paper) => paper.path),
    loader: () => this.store.loadRecords(),
  });
  protected readonly aiLinks = resource({
    params: () => ({
      paths: this.store.papers().map((paper) => paper.path),
      version: this.relations.version(),
    }),
    loader: ({ params }) => this.storage.aiLinks(params.paths),
  });
  private readonly shared = computed(() => {
    if (this.mode() !== 'citations' || !this.showShared()) {
      return new Map<string, number>();
    }
    return sharedReferences(
      citationEdges(this.store.papers(), this.store.records()).external,
      this.minCiting(),
      MAX_SHARED_REFERENCES,
    );
  });
  protected readonly externals = resource({
    params: () => {
      const shared = this.shared();
      return shared.size === 0 ? undefined : { shared, key: [...shared.keys()].sort().join('|') };
    },
    loader: ({ params }) => this.online.externalWorks(params.shared),
  });

  private readonly citeLinks = computed(() =>
    citationLinks(this.store.papers(), this.store.records(), this.externals.value() ?? []),
  );
  private readonly aiGraph = computed(() =>
    aiGraphLinks(
      this.aiLinks.value() ?? [],
      new Set(this.store.papers().map((paper) => paper.path)),
      this.minForce(),
    ),
  );
  /** Stored semantic map (null when never generated). */
  protected readonly semanticMap = computed(() => this.semantic.map.value() ?? null);
  /** Library papers added since the semantic map was generated. */
  protected readonly missingFromMap = computed(() => {
    const map = this.semanticMap();
    return map === null ? [] : papersMissingFromMap(map, this.store.papers());
  });
  private readonly semanticGraph = computed(() => {
    const map = this.semanticMap();
    return map === null
      ? []
      : semanticLinks(map, new Set(this.store.papers().map((paper) => paper.path)));
  });
  /** Links of the current mode. */
  private readonly drawable = computed((): GraphLink[] => {
    switch (this.mode()) {
      case 'citations':
        return this.citeLinks();
      case 'ai':
        return this.aiGraph();
      case 'semantic':
        return this.semanticGraph();
    }
  });
  /** Node ids that are not library papers: shared references, or themes. */
  private readonly extraIds = computed(() => {
    if (this.mode() === 'citations') {
      return (this.externals.value() ?? []).map((work) => work.openalexId);
    }
    const map = this.semanticMap();
    return this.mode() === 'semantic' && map !== null
      ? map.themes.map((theme) => themeNodeId(theme.id))
      : [];
  });
  private readonly layout = computed(() => {
    const drawable = this.drawable();
    const externals = this.mode() === 'citations' ? (this.externals.value() ?? []) : [];
    const visible = visibleNodes(
      [...this.store.papers().map((paper) => paper.path), ...this.extraIds()],
      drawable,
      this.view(),
    );
    const links = drawable.filter((link) => visible.has(link.source) && visible.has(link.target));
    const degrees = degreesOf(links);
    const map = this.semanticMap();
    const nodes = [
      ...mapNodes(
        this.store.papers().filter((paper) => visible.has(paper.path)),
        externals.filter((work) => visible.has(work.openalexId)),
        degrees,
        this.view(),
      ),
      ...(this.mode() === 'semantic' && map !== null ? themeNodes(map, degrees, visible) : []),
    ];
    return { visible, links, nodes, externals };
  });
  /** Cluster layout of the semantic map (null outside semantic mode or without a map). */
  private readonly placement = computed(() => {
    const map = this.semanticMap();
    return this.mode() === 'semantic' && map !== null
      ? semanticLayout(
          map,
          this.store.papers().map((paper) => paper.path),
        )
      : null;
  });
  private readonly clusters = computed(() => {
    const placement = this.placement();
    return placement === null ? [] : visibleClusters(placement, this.layout().visible);
  });
  protected readonly nodes = computed(() => {
    const labels = this.theme.dark() ? DARK_LABELS : LIGHT_LABELS;
    const placement = this.placement();
    if (placement === null) {
      return toGraphNodes(this.layout().nodes, labels.color);
    }
    const papers = this.layout().nodes.filter((node) => node.kind !== 'theme');
    return toSemanticNodes(papers, this.clusters(), placement, labels);
  });
  /** Semantic mode draws no line: place and color tell the theme. */
  protected readonly edges = computed(() =>
    this.placement() === null ? toGraphEdges(this.layout().links) : [],
  );
  protected readonly halos = computed(() => toHalos(this.clusters()));
  protected readonly caption = computed(() => {
    const { nodes, links } = this.layout();
    const papers = nodes.filter((node) => node.kind === 'library' || node.kind === 'focus').length;
    const others = nodes.length - papers;
    switch (this.mode()) {
      case 'citations':
        return `${String(papers)} papers · ${String(others)} shared reference(s) outside the library (grey) · ${String(links.length)} citation(s) · arrow = cites`;
      case 'ai':
        return `${String(papers)} papers · ${String(links.length)} AI relation(s) · line width = strength · hover a line for the reason`;
      case 'semantic':
        return `${String(papers)} papers · ${String(others)} theme(s) · color = main theme · papers between clusters share both themes`;
    }
  });
  protected readonly options = computed<Options>(() => ({
    autoResize: true,
    interaction: { hover: true, tooltipDelay: 120 },
    edges: {
      arrows: { to: { enabled: this.mode() === 'citations', scaleFactor: 0.6 } },
      color: { color: '#9ca3af', highlight: '#7700a7' },
      smooth: { enabled: true, type: 'continuous', roundness: 0.4 },
    },
    physics: {
      // Semantic mode places every node itself.
      enabled: !this.view().timeline && this.mode() !== 'semantic',
      stabilization: { iterations: STABILIZATION_ITERATIONS, fit: true },
      minVelocity: MIN_VELOCITY,
      barnesHut: {
        gravitationalConstant: GRAVITATIONAL_CONSTANT,
        springLength: SPRING_LENGTH,
        avoidOverlap: AVOID_OVERLAP,
        damping: DAMPING,
      },
    },
    layout: this.view().timeline
      ? {
          hierarchical: {
            enabled: true,
            direction: 'LR',
            levelSeparation: LEVEL_SEPARATION,
            nodeSpacing: NODE_SPACING,
          },
        }
      : { hierarchical: false },
  }));

  /** Title of every node: papers, shared references, themes. */
  private readonly nodeTitles = computed(
    () =>
      new Map<string, string>([
        ...this.store.papers().map((paper) => [paper.path, displayTitle(paper)] as const),
        ...(this.externals.value() ?? []).map((work) => [work.openalexId, work.title] as const),
        ...(this.semanticMap()?.themes ?? []).map(
          (theme) => [themeNodeId(theme.id), theme.label] as const,
        ),
      ]),
  );
  protected readonly target = computed(() => {
    const clicked = this.clicked();
    return clicked !== null && this.layout().visible.has(clicked) ? clicked : this.focus();
  });
  protected readonly details = computed(() => this.detailsOf(this.target()));
  protected readonly recordsLoading = this.recordsLoad.isLoading;

  /**
   * Details of a node.
   *
   * @param id - Node id.
   * @returns Paper or external work details, with connections.
   */
  private detailsOf(id: string | null): DetailsView | null {
    if (id === null) {
      return null;
    }
    const connections = connectionsOf(
      id,
      [...this.citeLinks(), ...this.aiGraph(), ...this.semanticGraph()],
      this.nodeTitles(),
    );
    const theme = this.semanticMap()?.themes.find((item) => themeNodeId(item.id) === id);
    if (theme !== undefined) {
      return { kind: 'theme', theme, connections };
    }
    const paper = this.store.papers().find((item) => item.path === id);
    if (paper !== undefined) {
      return { kind: 'paper', paper, record: this.store.records().get(id) ?? null, connections };
    }
    const work = (this.externals.value() ?? []).find((item) => item.openalexId === id);
    return work === undefined ? null : { kind: 'external', work, connections };
  }

  /**
   * Badge text of a connection.
   *
   * @param connection - Connection.
   * @returns Label.
   */
  protected relationLabel(connection: Connection): string {
    switch (connection.relation) {
      case 'cites':
        return 'Cites';
      case 'cited-by':
        return 'Cited by';
      case 'ai':
        return `AI · ${connection.force.toFixed(1)}`;
      case 'theme':
        return 'Theme';
      case 'paper':
        return 'Paper';
    }
  }

  /** Confirm then start the AI relation search (token-heavy). */
  protected confirmFind(): void {
    if (this.relations.running()) {
      return;
    }
    const sources = this.aiSources();
    const papers = this.store.papers();
    const minForce = this.minForce();
    this.confirm.confirm({
      header: 'Find AI relations',
      message: `Compare ${String(sources.length)} paper(s) with ${String(papers.length - 1)} other(s) using the AI? This uses a lot of tokens.`,
      icon: 'pi pi-exclamation-triangle',
      acceptButtonProps: { label: 'Find relations', severity: 'warn' },
      rejectButtonProps: { label: 'Cancel', severity: 'secondary', text: true },
      accept: () => {
        this.relations.find(sources, papers, minForce);
      },
    });
  }

  /** Confirm then (re)build the semantic map of every paper (token-heavy, replaces the stored one). */
  protected confirmGenerate(): void {
    if (this.semantic.running()) {
      return;
    }
    const papers = this.store.papers();
    const replacing = this.semanticMap() !== null;
    this.confirm.confirm({
      header: replacing ? 'Regenerate the semantic map' : 'Generate the semantic map',
      message: `Let the AI read the summaries of ${String(papers.length)} paper(s) and group them by theme?${replacing ? ' The current map is replaced.' : ''} This uses a lot of tokens.`,
      icon: 'pi pi-exclamation-triangle',
      acceptButtonProps: { label: replacing ? 'Regenerate' : 'Generate', severity: 'warn' },
      rejectButtonProps: { label: 'Cancel', severity: 'secondary', text: true },
      accept: () => {
        this.semantic.generate(papers);
      },
    });
  }
}
