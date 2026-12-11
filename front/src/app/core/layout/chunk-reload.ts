import { LocationStrategy } from '@angular/common';
import { inject } from '@angular/core';
import type { NavigationError } from '@angular/router';

/**
 * Messages of a lazy route chunk that failed to load (Chrome, Safari, Firefox, webpack). After the
 * front is rebuilt, the hashed chunks an open tab knows are gone: every link to a page not
 * loaded yet then silently did nothing until a reload.
 */
const CHUNK_ERROR =
  /Failed to fetch dynamically imported module|Importing a module script failed|error loading dynamically imported module|Loading chunk [\w-]+ failed/i;
/** Session storage key of the last reload: target URL and time. */
const RELOAD_MARK_KEY = 'ac.chunk-reload';
/** A second failure on the same page this soon after a reload is not retried (no reload loop). */
export const RELOAD_GUARD_MS = 10_000;

/** Last reload done for a missing chunk. */
interface ReloadMark {
  readonly url: string;
  readonly at: number;
}

/**
 * Whether an error is a lazy chunk that failed to load.
 *
 * @param error - Navigation error.
 * @returns True for chunk load failures.
 */
export function isChunkLoadError(error: unknown): boolean {
  const message = error instanceof Error ? error.message : String(error);
  return CHUNK_ERROR.test(message);
}

/**
 * Read the last reload mark.
 *
 * @param storage - Session storage, null when blocked.
 * @returns Mark, null when none or unreadable.
 */
function readMark(storage: Storage | null): ReloadMark | null {
  try {
    const parsed: unknown = JSON.parse(storage?.getItem(RELOAD_MARK_KEY) ?? 'null');
    return parsed !== null && typeof parsed === 'object' ? (parsed as ReloadMark) : null;
  } catch {
    return null;
  }
}

/**
 * Whether to load the page from the server: a chunk failed, and not right after doing so.
 *
 * @param error - Navigation error.
 * @param url - Target URL.
 * @param storage - Session storage (remembers the reload), null when blocked.
 * @param now - Current time in ms.
 * @returns True when the page should be loaded again (the mark is then saved).
 */
export function shouldReloadForChunk(
  error: unknown,
  url: string,
  storage: Storage | null,
  now: number,
): boolean {
  if (!isChunkLoadError(error)) {
    return false;
  }
  const mark = readMark(storage);
  if (mark?.url === url && now - mark.at < RELOAD_GUARD_MS) {
    return false;
  }
  try {
    storage?.setItem(RELOAD_MARK_KEY, JSON.stringify({ url, at: now }));
  } catch {
    // Storage blocked: reload anyway (the loop guard is lost, not the fix).
  }
  return true;
}

/**
 * Router navigation error handler: a page whose chunk is gone (new front version) is loaded
 * from the server, which serves the new version.
 *
 * @param navigation - Failed navigation.
 */
export function reloadOnChunkError(navigation: NavigationError): void {
  const target = inject(LocationStrategy).prepareExternalUrl(navigation.url);
  let storage: Storage | null = null;
  try {
    storage = sessionStorage;
  } catch {
    // Blocked storage.
  }
  if (shouldReloadForChunk(navigation.error, target, storage, Date.now())) {
    location.assign(target);
  }
}
