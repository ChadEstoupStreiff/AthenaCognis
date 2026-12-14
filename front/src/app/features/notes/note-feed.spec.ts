import { describe, expect, it, vi } from 'vitest';
import type { NotePage } from '../../core/files/files.api';
import { NOTE_PAGE_SIZE, NoteFeed } from './note-feed';

const ALL = Array.from(
  { length: 60 },
  (_, index) => `/shared/2026-11-01/notes/${String(index)}.md`,
);

/**
 * Page loader over a fixed list, filtering on a substring.
 *
 * @param query - Search text.
 * @param offset - Paths to skip.
 * @param limit - Page size.
 * @returns Page.
 */
function serve(query: string, offset: number, limit: number): Promise<NotePage> {
  const matching = ALL.filter((path) => path.includes(query));
  return Promise.resolve({
    paths: matching.slice(offset, offset + limit),
    has_more: offset + limit < matching.length,
  });
}

describe('NoteFeed', () => {
  it('loads the first page, then the next ones until the end', async () => {
    const feed = new NoteFeed(serve);
    await feed.reload('');
    expect(feed.paths()).toEqual(ALL.slice(0, NOTE_PAGE_SIZE));
    expect(feed.hasMore()).toBe(true);
    await feed.loadMore();
    await feed.loadMore();
    expect(feed.paths()).toEqual(ALL);
    expect(feed.hasMore()).toBe(false);
  });

  it('stops asking once everything is loaded', async () => {
    const loader = vi.fn(serve);
    const feed = new NoteFeed(loader);
    await feed.reload('/1');
    await feed.loadMore();
    expect(loader).toHaveBeenCalledTimes(1);
  });

  it('keeps the loaded count when the same search reloads', async () => {
    const feed = new NoteFeed(serve);
    await feed.reload('');
    await feed.loadMore();
    await feed.reload('');
    expect(feed.paths()).toHaveLength(2 * NOTE_PAGE_SIZE);
  });

  it('restarts from one page on a new search', async () => {
    const feed = new NoteFeed(serve);
    await feed.reload('');
    await feed.loadMore();
    await feed.reload('notes');
    expect(feed.paths()).toHaveLength(NOTE_PAGE_SIZE);
  });

  it('drops the answer of a request a reload overtook', async () => {
    let release: (page: NotePage) => void = () => undefined;
    const slow = new Promise<NotePage>((resolve) => {
      release = resolve;
    });
    const loader = vi.fn<typeof serve>().mockReturnValueOnce(slow).mockImplementation(serve);
    const feed = new NoteFeed(loader);
    const first = feed.reload('stale');
    await feed.reload('/5.md');
    release({ paths: ['/stale.md'], has_more: true });
    await first;
    expect(feed.paths()).toEqual(['/shared/2026-11-01/notes/5.md']);
    expect(feed.loading()).toBe(false);
  });
});
