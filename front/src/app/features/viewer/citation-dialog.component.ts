import {
  afterRenderEffect,
  ChangeDetectionStrategy,
  Component,
  computed,
  type ElementRef,
  inject,
  input,
  model,
  viewChild,
} from '@angular/core';
import type { CitationRect, CitationStatus, SummaryCitation } from '@domain/contracts';
import { ButtonModule } from 'primeng/button';
import { DialogModule } from 'primeng/dialog';
import { TagModule } from 'primeng/tag';
import { FileDetailsApi } from '../../core/files/file-details.api';

const PERCENT = 100;
const SCROLL_MARGIN_RATIO = 0.3;

const STATUS_LABELS: Readonly<Record<CitationStatus, string>> = {
  exact: 'Exact match',
  fuzzy: 'Close match',
  approximate: 'Sentence only',
};
const STATUS_SEVERITIES: Readonly<Record<CitationStatus, 'success' | 'warn' | 'secondary'>> = {
  exact: 'success',
  fuzzy: 'warn',
  approximate: 'secondary',
};
const STATUS_HELP: Readonly<Record<CitationStatus, string>> = {
  exact: 'The cited words were found verbatim.',
  fuzzy: 'The cited words were found with small differences.',
  approximate: 'The quote was not found: the whole cited sentence is shown.',
};

/** Highlight box in percent of the page image. */
interface HighlightBox {
  readonly left: number;
  readonly top: number;
  readonly width: number;
  readonly height: number;
}

/**
 * Convert a normalized rectangle to percent offsets.
 *
 * @param rect - Rectangle in 0..1 page coordinates.
 * @returns Box in percent.
 */
function toBox(rect: CitationRect): HighlightBox {
  return {
    left: rect.x0 * PERCENT,
    top: rect.y0 * PERCENT,
    width: (rect.x1 - rect.x0) * PERCENT,
    height: (rect.y1 - rect.y0) * PERCENT,
  };
}

/** Source passage of a summary citation: excerpt with the cited words marked, PDF page overlay. */
@Component({
  selector: 'ac-citation-dialog',
  imports: [ButtonModule, DialogModule, TagModule],
  template: `
    <p-dialog
      [header]="header()"
      [modal]="true"
      [dismissableMask]="true"
      [visible]="citation() !== null"
      (visibleChange)="$event ? null : selected.set(null)"
      [style]="{ width: 'min(920px, 98vw)' }"
    >
      @if (citation(); as cited) {
        <div class="meta">
          <p-tag [value]="statusLabel(cited)" [severity]="statusSeverity(cited)" />
          <span class="ac-muted">{{ statusHelp(cited) }}</span>
        </div>
        @if (stale()) {
          <p class="stale">
            <i class="pi pi-exclamation-triangle" aria-hidden="true"></i>
            The file changed since this summary: regenerate it if the passage looks wrong.
          </p>
        }
        <!-- One line: the excerpt keeps whitespace (pre-wrap). -->
        <blockquote class="excerpt">
          {{ excerptStart(cited) }}<mark>{{ cited.text }}</mark
          >{{ excerptEnd(cited) }}
        </blockquote>
        @if (pageUrl(); as url) {
          <div #pageView class="page-view">
            <div class="page">
              <img [src]="url" [alt]="'Page ' + pageLabel()" (load)="revealHighlight()" />
              @for (box of boxes(); track $index) {
                <div
                  class="highlight"
                  [class.first]="$first"
                  [style.left.%]="box.left"
                  [style.top.%]="box.top"
                  [style.width.%]="box.width"
                  [style.height.%]="box.height"
                ></div>
              }
            </div>
          </div>
        }
      }
      <ng-template #footer>
        <span class="ac-muted position">{{ position() }}</span>
        <p-button
          icon="pi pi-chevron-left"
          [text]="true"
          severity="secondary"
          ariaLabel="Previous citation"
          [disabled]="!previous()"
          (onClick)="select(previous())"
        />
        <p-button
          icon="pi pi-chevron-right"
          [text]="true"
          severity="secondary"
          ariaLabel="Next citation"
          [disabled]="!next()"
          (onClick)="select(next())"
        />
      </ng-template>
    </p-dialog>
  `,
  styles: `
    .meta {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 10px;
      margin-bottom: 12px;
      font-size: calc(12px * var(--ac-font-scale));
    }
    .stale {
      display: flex;
      align-items: center;
      gap: 8px;
      margin: 0 0 12px;
      color: #a16207;
      font-size: calc(12px * var(--ac-font-scale));
    }
    .excerpt {
      margin: 0 0 14px;
      padding: 10px 14px;
      border-left: 3px solid var(--p-primary-color);
      border-radius: 6px;
      background: var(--ac-code-background);
      line-height: 1.65;
      white-space: pre-wrap;
      overflow-wrap: anywhere;
    }
    mark {
      padding: 1px 2px;
      border-radius: 3px;
      background: color-mix(in srgb, #facc15 55%, transparent);
      color: inherit;
    }
    .page-view {
      max-height: 62vh;
      overflow: auto;
      border: 1px solid var(--ac-panel-border);
      border-radius: 8px;
      background: var(--ac-code-background);
    }
    .page {
      position: relative;
    }
    .page img {
      display: block;
      width: 100%;
      height: auto;
    }
    .highlight {
      position: absolute;
      border-radius: 2px;
      background: color-mix(in srgb, #facc15 45%, transparent);
      outline: 2px solid color-mix(in srgb, #eab308 80%, transparent);
      mix-blend-mode: multiply;
      pointer-events: none;
    }
    .position {
      margin-right: auto;
      font-size: calc(12px * var(--ac-font-scale));
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class CitationDialogComponent {
  private readonly details = inject(FileDetailsApi);

  /** Shared path of the summarized file. */
  readonly path = input.required<string>();
  /** Every citation of the summary. */
  readonly citations = input.required<readonly SummaryCitation[]>();
  /** File changed since the summary. */
  readonly stale = input(false);
  /** Number of the citation shown, null when closed. */
  readonly selected = model<number | null>(null);

  private readonly pageView = viewChild<ElementRef<HTMLElement>>('pageView');

  /** Re-center the highlight when another citation of an already loaded page is shown. */
  constructor() {
    afterRenderEffect(() => {
      this.boxes();
      this.revealHighlight();
    });
  }

  protected readonly citation = computed(
    () => this.citations().find((citation) => citation.number === this.selected()) ?? null,
  );
  private readonly index = computed(() => {
    const current = this.citation();
    return current === null ? -1 : this.citations().indexOf(current);
  });
  protected readonly previous = computed(() => this.citations()[this.index() - 1] ?? null);
  protected readonly next = computed(() =>
    this.index() === -1 ? null : (this.citations()[this.index() + 1] ?? null),
  );
  protected readonly position = computed(
    () => `Citation ${this.index() + 1} of ${this.citations().length}`,
  );
  protected readonly pageLabel = computed(() => (this.citation()?.page ?? 0) + 1);
  protected readonly header = computed(() => {
    const page = this.citation()?.page;
    return page === null || page === undefined ? 'Source' : `Source · page ${page + 1}`;
  });
  /** Rectangles drawn on the citation page (a span crossing pages shows its first page). */
  protected readonly boxes = computed(() => {
    const cited = this.citation();
    if (cited === null) {
      return [];
    }
    return cited.rects.filter((rect) => rect.page === cited.page).map(toBox);
  });
  protected readonly pageUrl = computed(() => {
    const page = this.citation()?.page ?? null;
    if (page === null || this.boxes().length === 0) {
      return null;
    }
    return this.details.citedPageUrl(this.path(), page);
  });

  /**
   * Label of a citation precision.
   *
   * @param citation - Citation.
   * @returns Label.
   */
  protected statusLabel(citation: SummaryCitation): string {
    return STATUS_LABELS[citation.status];
  }

  /**
   * Tag color of a citation precision.
   *
   * @param citation - Citation.
   * @returns PrimeNG severity.
   */
  protected statusSeverity(citation: SummaryCitation): 'success' | 'warn' | 'secondary' {
    return STATUS_SEVERITIES[citation.status];
  }

  /**
   * Explanation of a citation precision.
   *
   * @param citation - Citation.
   * @returns Sentence.
   */
  protected statusHelp(citation: SummaryCitation): string {
    return STATUS_HELP[citation.status];
  }

  /**
   * Text before the cited words, with an ellipsis when cut.
   *
   * @param citation - Citation.
   * @returns Leading context.
   */
  protected excerptStart(citation: SummaryCitation): string {
    return citation.before === '' ? '' : `…${citation.before}`;
  }

  /**
   * Text after the cited words, with an ellipsis when cut.
   *
   * @param citation - Citation.
   * @returns Trailing context.
   */
  protected excerptEnd(citation: SummaryCitation): string {
    return citation.after === '' ? '' : `${citation.after}…`;
  }

  /**
   * Show another citation.
   *
   * @param citation - Citation, ignored when null.
   */
  protected select(citation: SummaryCitation | null): void {
    if (citation !== null) {
      this.selected.set(citation.number);
    }
  }

  /** Scroll the page view so the first highlight sits in its upper part. */
  protected revealHighlight(): void {
    const view = this.pageView()?.nativeElement;
    const first = view?.querySelector<HTMLElement>('.highlight.first');
    if (view === undefined || first === null || first === undefined) {
      return;
    }
    view.scrollTop = Math.max(first.offsetTop - view.clientHeight * SCROLL_MARGIN_RATIO, 0);
  }
}
