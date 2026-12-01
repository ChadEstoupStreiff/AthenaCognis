/** Number of past queries kept per search bar. */
export const SEARCH_HISTORY_LIMIT = 10;

const STORAGE_PREFIX = 'ac.search-history.';

/**
 * History with the query moved to the front, deduplicated and capped.
 *
 * @param history - Current entries, most recent first.
 * @param query - Query to record.
 * @param limit - Maximum entries kept.
 * @returns New history (unchanged when the query is blank).
 */
export function pushSearchHistory(
  history: readonly string[],
  query: string,
  limit: number = SEARCH_HISTORY_LIMIT,
): string[] {
  const trimmed = query.trim();
  if (trimmed === '') {
    return [...history];
  }
  const lower = trimmed.toLowerCase();
  return [trimmed, ...history.filter((entry) => entry.toLowerCase() !== lower)].slice(0, limit);
}

/**
 * Entries matching the typed text, without the text itself.
 *
 * @param history - Entries, most recent first.
 * @param text - Current input value.
 * @returns Matching entries in history order.
 */
export function matchSearchHistory(history: readonly string[], text: string): string[] {
  const needle = text.trim().toLowerCase();
  return history.filter((entry) => {
    const lower = entry.toLowerCase();
    return lower !== needle && lower.includes(needle);
  });
}

/**
 * Stored history for a search bar, or empty when missing or unreadable.
 *
 * @param key - Search bar identifier.
 * @returns Entries, most recent first.
 */
export function readSearchHistory(key: string): string[] {
  try {
    const parsed: unknown = JSON.parse(localStorage.getItem(STORAGE_PREFIX + key) ?? '[]');
    return Array.isArray(parsed)
      ? parsed.filter((entry): entry is string => typeof entry === 'string')
      : [];
  } catch {
    // Storage unavailable or corrupted: start fresh.
    return [];
  }
}

/**
 * Save a search bar's history.
 *
 * @param key - Search bar identifier.
 * @param history - Entries, most recent first.
 */
export function writeSearchHistory(key: string, history: readonly string[]): void {
  try {
    localStorage.setItem(STORAGE_PREFIX + key, JSON.stringify(history));
  } catch {
    // Storage unavailable (private mode): history lasts for this page only.
  }
}
