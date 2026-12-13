import { ChangeDetectionStrategy, Component, computed, inject, input } from '@angular/core';
import { NotifyService } from '../../core/notify/notify.service';
import { MarkdownViewComponent } from '../../shared/ui/markdown-view.component';
import type { NoteKind } from './note-kinds';

const WORDS_PER_MINUTE = 230;

/** One AI note as a readable document: header with length and copy, comfortable typography. */
@Component({
  selector: 'ac-note-view',
  imports: [MarkdownViewComponent],
  template: `
    <article class="note">
      <header class="note-head">
        <h2><i [class]="kind().icon" aria-hidden="true"></i>{{ kind().label }}</h2>
        <span class="ac-muted meta">{{ words() }} words · {{ readMinutes() }} min read</span>
        <button type="button" class="copy" (click)="copy()">
          <i class="pi pi-copy" aria-hidden="true"></i> Copy
        </button>
      </header>
      <ac-markdown-view class="doc" [source]="display() ?? text()" />
    </article>
  `,
  styleUrl: './note-view.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class NoteViewComponent {
  private readonly notify = inject(NotifyService);

  /** Note kind (title, icon). */
  readonly kind = input.required<NoteKind>();
  /** Markdown text (copied, counted). */
  readonly text = input.required<string>();
  /** Markdown shown instead, with highlighted speakers; null shows the text. */
  readonly display = input<string | null>(null);

  protected readonly words = computed(() => this.text().split(/\s+/).filter(Boolean).length);
  protected readonly readMinutes = computed(() =>
    Math.max(1, Math.round(this.words() / WORDS_PER_MINUTE)),
  );

  /** Copy the Markdown. */
  protected async copy(): Promise<void> {
    await navigator.clipboard.writeText(this.text());
    this.notify.success(`${this.kind().label} copied`);
  }
}
