const FIRST_RETRY_MS = 1000;
const MAX_RETRY_MS = 30000;
const HTTP_BAD_REQUEST = 400;
const HTTP_NOT_FOUND = 404;
const HTTP_GONE = 410;

/** What to do with a chunk the server did not accept. */
export type ChunkFailure = 'retry' | 'drop-chunk' | 'drop-meeting';

/**
 * Delay before retrying a failed send (doubling, capped).
 *
 * @param attempt - Failures in a row, from 1.
 * @returns Milliseconds.
 */
export function retryDelay(attempt: number): number {
  return Math.min(MAX_RETRY_MS, FIRST_RETRY_MS * 2 ** Math.max(0, attempt - 1));
}

/**
 * Decide what a failed send means.
 *
 * Network errors (status 0) and server errors are retried; a refused chunk can never succeed;
 * a deleted meeting needs none of its chunks.
 *
 * @param status - HTTP status, 0 without response.
 * @returns Action.
 */
export function chunkFailure(status: number): ChunkFailure {
  if (status === HTTP_NOT_FOUND || status === HTTP_GONE) {
    return 'drop-meeting';
  }
  return status === HTTP_BAD_REQUEST ? 'drop-chunk' : 'retry';
}
