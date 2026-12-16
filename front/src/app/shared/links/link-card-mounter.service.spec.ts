import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { LinkPreviewService } from '../../core/links/link-preview.service';
import { linkCardHtml } from '../text/link-card';
import { LinkCardMounter } from './link-card-mounter.service';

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

/** IntersectionObserver stub reporting every element visible at once. */
class VisibleObserver {
  /**
   * @param callback - Observer callback.
   */
  constructor(private readonly callback: (entries: { isIntersecting: boolean }[]) => void) {}

  /** Report the element visible on the next task. */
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

describe('LinkCardMounter', () => {
  beforeEach(() => {
    vi.stubGlobal('IntersectionObserver', VisibleObserver);
    TestBed.configureTestingModule({
      providers: [
        provideRouter([]),
        provideHttpClient(),
        provideHttpClientTesting(),
        {
          provide: LinkPreviewService,
          useValue: {
            preview: () =>
              Promise.resolve({
                kind: 'task',
                task: {
                  id: '1',
                  title: 'Buy milk',
                  description: null,
                  start_date: null,
                  end_date: null,
                  completed: null,
                  priority: 2,
                  dependencies: [],
                  projects: ['Home'],
                  tags: [],
                  files: [],
                  calendars: [],
                  contacts: [],
                },
              }),
          },
        },
      ],
    });
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('shows a skeleton, then the loaded card', async () => {
    const root = document.createElement('div');
    root.innerHTML = linkCardHtml('/work?task=1', 'Buy milk');
    document.body.append(root);
    const host = root.firstElementChild as HTMLElement;
    const dispose = TestBed.inject(LinkCardMounter).mount(host, '/work?task=1', 'Buy milk');
    expect(host.querySelector('.ac-link-skeleton')).not.toBeNull();
    await settle(() => host.textContent.includes('Buy milk'));
    expect(host.textContent).toContain('Buy milk');
    expect(host.textContent).toContain('High');
    dispose();
    root.remove();
  });
});
