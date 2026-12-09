import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  input,
  linkedSignal,
  resource,
} from '@angular/core';
import { ButtonModule } from 'primeng/button';
import { TagModule } from 'primeng/tag';
import { FileDetailsApi } from '../../core/files/file-details.api';
import { JobsStore } from '../../core/jobs/jobs.store';
import { NotifyService } from '../../core/notify/notify.service';
import { DataSync } from '../../core/state/data-sync.service';
import { MarkdownViewComponent } from '../../shared/ui/markdown-view.component';
import { CitationDialogComponent } from './citation-dialog.component';
import { citationMarkup, citationNumberOf } from './citation-markup';

const CHARS_PER_LINE = 70;

/** AI summary of a file: keywords, rendered text, summarize / refresh. */
@Component({
  selector: 'ac-summary-block',
  imports: [ButtonModule, TagModule, MarkdownViewComponent, CitationDialogComponent],
  host: { '(click)': 'openCitation($event)', '(keydown.enter)': 'openCitation($event)' },
  template: `
    <section class="block">
      <h3>Summary</h3>
      @if (summary.value(); as record) {
        @if (record.keywords.length > 0) {
          <div class="row-actions">
            @for (keyword of record.keywords; track keyword) {
              <p-tag [value]="keyword" severity="secondary" />
            }
          </div>
        }
        <div
          class="summary-text"
          [class.clamped]="clamped()"
          [style.--ac-clamp-lines]="collapsedLines()"
        >
          <ac-markdown-view [source]="summaryText()" />
        </div>
        @if (record.citations.length > 0) {
          <ac-citation-dialog
            [path]="path()"
            [citations]="record.citations"
            [stale]="record.citations_stale"
            [(selected)]="selectedCitation"
          />
        }
        @if (collapsible()) {
          <button type="button" class="more" (click)="expanded.set(!expanded())">
            {{ expanded() ? 'Show less' : 'Show more' }}
          </button>
        }
        @if (record.citations.length > 0 && !clamped()) {
          <ol class="citations" aria-label="Citations">
            @for (citation of record.citations; track citation.number) {
              <li>
                <button
                  type="button"
                  class="ac-cite"
                  [class]="citation.status"
                  [attr.data-cite]="citation.number"
                  [attr.aria-label]="'Open source ' + citation.number"
                >
                  {{ citation.number }}
                </button>
                <span class="citation-text" [title]="citation.text">“{{ citation.text }}”</span>
                @if (citation.page !== null) {
                  <span class="ac-muted page">p. {{ citation.page + 1 }}</span>
                }
              </li>
            }
          </ol>
        }
      } @else if (!summary.isLoading()) {
        <p class="empty">No summary yet.</p>
      }
      @if (!readonly()) {
        <div class="row-actions">
          <p-button
            [label]="summary.value() ? 'Regenerate summary' : 'Summarize'"
            icon="pi pi-sparkles"
            size="small"
            [outlined]="true"
            (onClick)="summarize()"
          />
          <p-button
            icon="pi pi-refresh"
            size="small"
            [text]="true"
            ariaLabel="Refresh"
            (onClick)="refresh()"
          />
        </div>
      }
    </section>
  `,
  styleUrl: './inspector.scss',
  styles: `
    .citations {
      display: flex;
      flex-direction: column;
      gap: 6px;
      margin: 0;
      padding: 8px 0 0;
      border-top: 1px solid var(--ac-panel-border);
      list-style: none;
      font-size: calc(13px * var(--ac-font-scale));
    }
    .citations li {
      display: flex;
      align-items: baseline;
      gap: 8px;
      min-width: 0;
    }
    .citations .ac-cite {
      flex: none;
      margin-left: 0;
      vertical-align: baseline;
    }
    .citation-text {
      flex: 1;
      min-width: 0;
      display: -webkit-box;
      -webkit-line-clamp: 2;
      -webkit-box-orient: vertical;
      overflow: hidden;
      overflow-wrap: anywhere;
    }
    .page {
      flex: none;
      font-size: calc(12px * var(--ac-font-scale));
    }
    .summary-text.clamped {
      max-height: calc(var(--ac-clamp-lines) * 1.65em);
      overflow: hidden;
      mask-image: linear-gradient(to bottom, black 65%, transparent);
    }
    .more {
      align-self: flex-start;
      margin-top: -6px;
      padding: 0;
      border: none;
      background: none;
      color: var(--p-primary-color);
      font: inherit;
      font-size: calc(13px * var(--ac-font-scale));
      font-weight: 600;
      cursor: pointer;
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class SummaryBlockComponent {
  private readonly details = inject(FileDetailsApi);
  private readonly jobs = inject(JobsStore);
  private readonly notify = inject(NotifyService);
  private readonly sync = inject(DataSync);

  /** Shared path. */
  readonly path = input.required<string>();
  /** Show data only: no inputs or actions (side panel). */
  readonly readonly = input(false);
  /** Lines shown before "Show more" (0 = always full). */
  readonly collapsedLines = input(0);

  protected readonly expanded = linkedSignal({ source: this.path, computation: () => false });
  /** Citation shown in the source dialog, null when closed. */
  protected readonly selectedCitation = linkedSignal<string, number | null>({
    source: this.path,
    computation: () => null,
  });

  protected readonly summary = resource({
    params: () => ({ path: this.path(), version: this.sync.version('jobs')() }),
    loader: ({ params }) => this.details.summary(params.path),
  });

  /** Summary with clickable citation chips when it has citations. */
  protected readonly summaryText = computed(() => {
    const record = this.summary.value();
    if (!record) {
      return '';
    }
    return record.cited_summary === null
      ? record.summary
      : citationMarkup(record.cited_summary, record.citations);
  });

  protected readonly collapsible = computed(
    () =>
      this.collapsedLines() > 0 &&
      (this.summary.value()?.summary.length ?? 0) > this.collapsedLines() * CHARS_PER_LINE,
  );
  protected readonly clamped = computed(() => this.collapsible() && !this.expanded());

  /**
   * Open the source of a clicked (or Enter-pressed) citation chip.
   *
   * @param event - Click or keydown event.
   */
  protected openCitation(event: Event): void {
    const citation = citationNumberOf(event.target);
    if (citation !== null) {
      event.preventDefault();
      this.selectedCitation.set(citation);
    }
  }

  /** Queue a summary (waits for OCR/transcription when needed). */
  protected summarize(): void {
    this.jobs.runPipeline({ paths: [this.path()], operations: ['summary'] });
    this.notify.info('Summary requested', 'It appears here when the job completes.');
  }

  /** Refresh AI results. */
  protected refresh(): void {
    this.sync.invalidate('jobs');
  }
}
