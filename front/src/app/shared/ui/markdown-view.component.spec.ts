import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { LinkPreviewService } from '../../core/links/link-preview.service';
import { MarkdownViewComponent } from './markdown-view.component';

const SETTLE_TIMEOUT_MS = 3000;
const SETTLE_STEP_MS = 20;

/**
 * Run change detection until a condition holds (the card component is imported lazily).
 *
 * @param done - Condition.
 */
async function settle(done: () => boolean): Promise<void> {
  const deadline = Date.now() + SETTLE_TIMEOUT_MS;
  while (!done() && Date.now() < deadline) {
    await new Promise((resolve) => setTimeout(resolve, SETTLE_STEP_MS));
    TestBed.tick();
  }
}

/** IntersectionObserver stub reporting every element visible on the next task. */
class VisibleObserver {
  /**
   * @param callback - Observer callback.
   */
  constructor(private readonly callback: (entries: { isIntersecting: boolean }[]) => void) {}

  /** Report the element visible. */
  observe(): void {
    setTimeout(() => {
      this.callback([{ isIntersecting: true }]);
    }, 0);
  }

  /** No-op. */
  disconnect(): undefined {
    return undefined;
  }
}

describe('MarkdownViewComponent', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  // Regression: Markdown view → card mounter → card → Markdown view was a circular import
  // (NG0919), so link preview cards never rendered.
  it('mounts link preview cards', async () => {
    vi.stubGlobal('IntersectionObserver', VisibleObserver);
    TestBed.configureTestingModule({
      providers: [
        provideRouter([]),
        provideHttpClient(),
        provideHttpClientTesting(),
        {
          provide: LinkPreviewService,
          useValue: { preview: () => Promise.resolve({ kind: 'tag', name: 'ideas' }) },
        },
      ],
    });
    const fixture = TestBed.createComponent(MarkdownViewComponent);
    fixture.componentRef.setInput('source', 'Intro\n\n![Ideas](/library?tags=ideas)\n');
    await fixture.whenStable();
    await settle(
      () => (fixture.nativeElement as HTMLElement).querySelector('.ac-link-card .card') !== null,
    );
    const card = (fixture.nativeElement as HTMLElement).querySelector('.ac-link-card .card');
    expect(card?.textContent).toContain('Tag · open its files in the Library');
  });
});
