import {
  afterNextRender,
  ChangeDetectionStrategy,
  Component,
  computed,
  DestroyRef,
  effect,
  type ElementRef,
  inject,
  input,
  output,
  untracked,
  viewChild,
} from '@angular/core';
import { DataSet, type Edge, Network, type Node, type Options } from 'vis-network/standalone';

/** Graph node. */
export interface GraphNode extends Node {
  readonly id: string;
}

/** Graph edge. */
export interface GraphEdge extends Edge {
  readonly id: string;
  readonly from: string;
  readonly to: string;
}

/** Soft colored disc drawn under the nodes (cluster backdrop). */
export interface GraphHalo {
  readonly x: number;
  readonly y: number;
  readonly radius: number;
  /** `#rrggbb` color. */
  readonly color: string;
}

const DEFAULT_HEIGHT = 420;
/** Halo opacity at its center, as a hex alpha byte (fades to 0 at the rim). */
const HALO_CORE_ALPHA = '38';
const HALO_RIM_ALPHA = '00';

/**
 * Whether options leave the physics simulation on (vis-network default: on).
 *
 * @param options - vis-network options.
 * @returns Physics on.
 */
function physicsOn(options: Options): boolean {
  const physics = options.physics as boolean | { enabled?: boolean } | undefined;
  return typeof physics === 'boolean' ? physics : physics?.enabled !== false;
}

/**
 * vis-network wrapper: data updates in place, nodes keep their positions, new layouts settle off
 * screen (no wiggle); emits node clicks.
 */
@Component({
  selector: 'ac-graph',
  template: `<div #host class="graph" [style.height]="cssHeight()"></div>`,
  styles: `
    :host {
      display: block;
    }
    .graph {
      width: 100%;
      border-radius: 10px;
      background: var(--ac-code-background);
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class GraphComponent {
  private readonly host = viewChild.required<ElementRef<HTMLDivElement>>('host');
  private readonly nodeSet = new DataSet<GraphNode>();
  private readonly edgeSet = new DataSet<GraphEdge>();
  private network: Network | null = null;

  /** Nodes. */
  readonly nodes = input<readonly GraphNode[]>([]);
  /** Edges. */
  readonly edges = input<readonly GraphEdge[]>([]);
  /** vis-network options. */
  readonly options = input<Options>({});
  /** Discs drawn under the nodes, in graph coordinates. */
  readonly halos = input<readonly GraphHalo[]>([]);
  /** Height in pixels, or null to fill the host (give the host a height). */
  readonly height = input<number | null>(DEFAULT_HEIGHT);
  /** CSS height of the canvas box. */
  protected readonly cssHeight = computed(() => {
    const height = this.height();
    return height === null ? '100%' : `${String(height)}px`;
  });
  /** Emits the id of a clicked node. */
  readonly nodeClick = output<string>();

  /** Create the network after render and keep options and data in sync. */
  constructor() {
    afterNextRender(() => {
      this.network = new Network(
        this.host().nativeElement,
        { nodes: this.nodeSet, edges: this.edgeSet },
        untracked(() => this.options()),
      );
      this.network.on('click', (params: { nodes: string[] }) => {
        const [id] = params.nodes;
        if (id !== undefined) {
          this.nodeClick.emit(id);
        }
      });
      this.network.on('beforeDrawing', (context: CanvasRenderingContext2D) => {
        this.drawHalos(context);
      });
    });
    effect(() => {
      // One effect: options first, so the data settles with the physics of the new view.
      const options = this.options();
      const nodes = this.nodes();
      const edges = this.edges();
      this.halos();
      this.network?.setOptions(options);
      this.load(nodes, edges);
      this.settle(options);
    });
    inject(DestroyRef).onDestroy(() => {
      this.network?.destroy();
    });
  }

  /**
   * Replace the data; nodes already drawn keep their position unless the new data places them.
   *
   * @param nodes - Nodes.
   * @param edges - Edges.
   */
  private load(nodes: readonly GraphNode[], edges: readonly GraphEdge[]): void {
    const positions = this.network?.getPositions() ?? {};
    this.replace(
      this.nodeSet,
      nodes.map((node) => {
        const known = positions[node.id];
        return node.x === undefined && known !== undefined ? { ...node, ...known } : node;
      }),
    );
    this.replace(this.edgeSet, edges);
  }

  /**
   * Settle the layout before showing it: stabilize off screen with physics, else fit the view.
   *
   * @param options - Current options.
   */
  private settle(options: Options): void {
    if (this.network === null) {
      return;
    }
    if (physicsOn(options)) {
      this.network.stabilize();
    } else {
      this.network.fit();
    }
  }

  /**
   * Draw the halos under the nodes.
   *
   * @param context - Canvas context, in graph coordinates.
   */
  private drawHalos(context: CanvasRenderingContext2D): void {
    for (const halo of this.halos()) {
      const gradient = context.createRadialGradient(halo.x, halo.y, 0, halo.x, halo.y, halo.radius);
      gradient.addColorStop(0, `${halo.color}${HALO_CORE_ALPHA}`);
      gradient.addColorStop(1, `${halo.color}${HALO_RIM_ALPHA}`);
      context.fillStyle = gradient;
      context.beginPath();
      context.arc(halo.x, halo.y, halo.radius, 0, 2 * Math.PI);
      context.fill();
    }
  }

  /**
   * Replace the content of a data set.
   *
   * @param set - Data set.
   * @param items - New items.
   */
  private replace<T extends { readonly id: string }>(set: DataSet<T>, items: readonly T[]): void {
    set.clear();
    set.add([...items]);
  }
}
