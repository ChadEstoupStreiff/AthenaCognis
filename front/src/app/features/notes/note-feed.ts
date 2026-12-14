import { signal } from '@angular/core';
import type { NotePage } from '../../core/files/files.api';

/** Post-its loaded per page. */
export const NOTE_PAGE_SIZE = 25;

/** Loads one page of post-its. */
export type NotePageLoader = (query: string, offset: number, limit: number) => Promise<NotePage>;

/** Post-it list loaded page by page: reset on search or change, extended on scroll. */
export class NoteFeed {
  /** Loaded post-its, newest first. */
  readonly paths = signal<readonly string[]>([]);
  /** More post-its wait on the server. */
  readonly hasMore = signal(false);
  /** A page is on its way. */
  readonly loading = signal(false);
  private query = '';
  /** Bumped on each reload: answers of older requests are dropped. */
  private generation = 0;

  /**
   * Create a feed.
   *
   * @param loadPage - Page loader.
   */
  constructor(private readonly loadPage: NotePageLoader) {}

  /**
   * Load the first pages again, keeping as many post-its as are shown (at least one page).
   *
   * @param query - Search text.
   * @returns Resolves once loaded (rejects when the page cannot be loaded).
   */
  async reload(query: string): Promise<void> {
    const keep = query === this.query ? this.paths().length : 0;
    this.query = query;
    await this.fetch(0, Math.max(NOTE_PAGE_SIZE, keep), []);
  }

  /**
   * Load the next page (no-op while loading or at the end).
   *
   * @returns Resolves once loaded (rejects when the page cannot be loaded).
   */
  async loadMore(): Promise<void> {
    if (this.loading() || !this.hasMore()) {
      return;
    }
    const loaded = this.paths();
    await this.fetch(loaded.length, NOTE_PAGE_SIZE, loaded);
  }

  /**
   * Fetch a page and append it to the kept post-its, unless a reload started meanwhile.
   *
   * @param offset - Post-its to skip.
   * @param limit - Page size.
   * @param kept - Post-its the page follows.
   * @returns Resolves once stored.
   */
  private async fetch(offset: number, limit: number, kept: readonly string[]): Promise<void> {
    const generation = ++this.generation;
    this.loading.set(true);
    try {
      const page = await this.loadPage(this.query, offset, limit);
      if (generation !== this.generation) {
        return;
      }
      this.paths.set([...kept, ...page.paths]);
      this.hasMore.set(page.has_more);
    } finally {
      if (generation === this.generation) {
        this.loading.set(false);
      }
    }
  }
}
