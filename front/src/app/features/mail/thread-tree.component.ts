import { ChangeDetectionStrategy, Component, computed, input, output } from '@angular/core';
import type { MailDetail } from '@domain/contracts';
import { mailDateTime, mailTime, senderLabel } from './mail-model';
import { laneColor, layoutThreadTree, type ThreadTreeEdge } from './thread-tree';

/** Height of one message row (px), matching `.row` in the styles. */
const ROW_HEIGHT = 30;
/** Width of one lane (px). */
const LANE_WIDTH = 14;
/** Space left of the first lane (px). */
const GRAPH_PADDING = 6;
/** Fraction of a row above its center. */
const HALF_ROW = 0.5;
/** Radius of a message dot (px). */
const DOT_RADIUS = 4.5;
/** Fill of a message dot not shown (hollow, panel colored). */
const HOLLOW_FILL = 'var(--ac-panel-background)';
/** Message row of the graph, in display order. */
interface TreeRow {
  readonly mail: MailDetail;
  readonly x: number;
  readonly y: number;
  readonly color: string;
}

/** Drawn link between a message and a reply. */
interface TreePath {
  readonly d: string;
  readonly color: string;
}

/**
 * Horizontal center of a lane.
 *
 * @param lane - Lane.
 * @returns X (px).
 */
function laneX(lane: number): number {
  return GRAPH_PADDING + lane * LANE_WIDTH + LANE_WIDTH / 2;
}

/**
 * SVG path of a link: a curve into the reply's lane next to the parent, then straight.
 *
 * @param edge - Link.
 * @param rowY - Vertical center of a row.
 * @returns Path data.
 */
export function edgePath(edge: ThreadTreeEdge, rowY: (row: number) => number): string {
  const [x1, y1, x2, y2] = [
    laneX(edge.fromLane),
    rowY(edge.fromRow),
    laneX(edge.toLane),
    rowY(edge.toRow),
  ];
  if (x1 === x2) {
    return `M${x1} ${y1}L${x2} ${y2}`;
  }
  const bendY = y1 + Math.sign(y2 - y1) * ROW_HEIGHT;
  const middleY = (y1 + bendY) / 2;
  return `M${x1} ${y1}C${x1} ${middleY} ${x2} ${middleY} ${x2} ${bendY}L${x2} ${y2}`;
}

/** Conversation as a clickable branch graph (git log style): one row per message. */
@Component({
  selector: 'ac-mail-thread-tree',
  template: `
    <div class="tree" [style.--graph-width.px]="width()">
      <svg class="graph" [attr.width]="width()" [attr.height]="height()" aria-hidden="true">
        @for (path of paths(); track $index) {
          <path [attr.d]="path.d" [attr.stroke]="path.color" />
        }
        @for (row of rows(); track row.mail.id) {
          <circle
            [attr.cx]="row.x"
            [attr.cy]="row.y"
            [attr.r]="dotRadius"
            [attr.fill]="row.mail.id === selectedId() ? row.color : hollowFill"
            [attr.stroke]="row.color"
          />
        }
      </svg>
      <ol class="rows" aria-label="Conversation tree">
        @for (row of rows(); track row.mail.id) {
          <li>
            <button
              type="button"
              class="row"
              [class.selected]="row.mail.id === selectedId()"
              [class.unread]="!row.mail.is_read"
              [attr.aria-current]="row.mail.id === selectedId()"
              [title]="mailDateTime(row.mail.date)"
              (click)="selected.emit(row.mail.id)"
            >
              <strong class="name">{{ senderLabel(row.mail) }}</strong>
              <span class="snippet ac-muted">{{ row.mail.preview_title || row.mail.snippet }}</span>
              <time class="ac-muted">{{ mailTime(row.mail.date) }}</time>
            </button>
          </li>
        }
      </ol>
    </div>
  `,
  styles: `
    .tree {
      position: relative;
    }
    .graph {
      position: absolute;
      top: 0;
      left: 0;
      pointer-events: none;

      path {
        fill: none;
        stroke-width: 2;
      }
      circle {
        stroke-width: 2;
      }
    }
    .rows {
      margin: 0;
      padding: 0;
      list-style: none;
    }
    .row {
      display: flex;
      align-items: center;
      gap: 8px;
      width: 100%;
      height: 30px;
      padding: 0 8px 0 calc(var(--graph-width) + 4px);
      border: 0;
      border-radius: 6px;
      background: none;
      color: inherit;
      font: inherit;
      font-size: calc(13px * var(--ac-font-scale));
      text-align: left;
      cursor: pointer;

      &:hover {
        background: var(--p-content-hover-background);
      }
      &.selected {
        background: color-mix(in srgb, var(--p-primary-color) 12%, transparent);
      }
    }
    .name {
      flex: none;
      max-width: 40%;
      overflow: hidden;
      font-weight: 500;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    .unread .name {
      font-weight: 700;
    }
    .snippet {
      flex: 1;
      min-width: 0;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    time {
      flex: none;
      font-size: calc(12px * var(--ac-font-scale));
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class ThreadTreeComponent {
  /** Messages of the conversation, oldest first. */
  readonly messages = input.required<readonly MailDetail[]>();
  /** Newest message on top, else oldest first. */
  readonly newestFirst = input(true);
  /** Message highlighted (the one shown). */
  readonly selectedId = input<string | null>(null);
  /** Message clicked. */
  readonly selected = output<string>();

  private readonly tree = computed(() => layoutThreadTree(this.messages()));
  protected readonly width = computed(() => 2 * GRAPH_PADDING + this.tree().lanes * LANE_WIDTH);
  protected readonly height = computed(() => this.messages().length * ROW_HEIGHT);
  /** Vertical center of a layout row, flipped when the newest message is on top. */
  private readonly rowY = computed(() => {
    const last = this.messages().length - 1;
    const flip = this.newestFirst();
    return (row: number): number => ((flip ? last - row : row) + HALF_ROW) * ROW_HEIGHT;
  });
  protected readonly rows = computed<readonly TreeRow[]>(() => {
    const rowY = this.rowY();
    const rows = this.tree().nodes.map((node) => ({
      mail: node.mail,
      x: laneX(node.lane),
      y: rowY(node.row),
      color: laneColor(node.lane),
    }));
    return [...rows].sort((left, right) => left.y - right.y);
  });
  protected readonly paths = computed<readonly TreePath[]>(() =>
    this.tree().edges.map((edge) => ({
      d: edgePath(edge, this.rowY()),
      color: laneColor(edge.toLane),
    })),
  );

  protected readonly dotRadius = DOT_RADIUS;
  protected readonly hollowFill = HOLLOW_FILL;
  protected readonly senderLabel = senderLabel;
  protected readonly mailTime = mailTime;
  protected readonly mailDateTime = mailDateTime;
}
