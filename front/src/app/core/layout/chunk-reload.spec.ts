import { isChunkLoadError, RELOAD_GUARD_MS, shouldReloadForChunk } from './chunk-reload';

const CHUNK_GONE = new TypeError(
  'Failed to fetch dynamically imported module: https://x.org/chunk-AB12CD.js',
);

describe('chunk reload', () => {
  beforeEach(() => {
    sessionStorage.clear();
  });

  it('recognizes missing chunks of every browser, not other errors', () => {
    expect(isChunkLoadError(CHUNK_GONE)).toBe(true);
    expect(isChunkLoadError(new TypeError('Importing a module script failed.'))).toBe(true);
    expect(isChunkLoadError(new Error('error loading dynamically imported module'))).toBe(true);
    expect(isChunkLoadError(new Error('Cannot match any routes'))).toBe(false);
  });

  it('reloads a page whose chunk is gone, once per guard delay', () => {
    expect(shouldReloadForChunk(CHUNK_GONE, '/mail', sessionStorage, 1000)).toBe(true);
    expect(shouldReloadForChunk(CHUNK_GONE, '/mail', sessionStorage, 2000)).toBe(false);
    expect(shouldReloadForChunk(CHUNK_GONE, '/notes', sessionStorage, 2000)).toBe(true);
    expect(shouldReloadForChunk(CHUNK_GONE, '/notes', sessionStorage, 2000 + RELOAD_GUARD_MS)).toBe(
      true,
    );
  });

  it('leaves other navigation errors alone', () => {
    expect(shouldReloadForChunk(new Error('guard failed'), '/mail', sessionStorage, 0)).toBe(false);
  });
});
