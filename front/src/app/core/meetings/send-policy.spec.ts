import { chunkFailure, retryDelay } from './send-policy';

describe('chunk send policy', () => {
  it('doubles the retry delay up to 30 s', () => {
    expect([1, 2, 3, 6, 20].map(retryDelay)).toEqual([1000, 2000, 4000, 30000, 30000]);
  });

  it('retries network and server errors, drops what can never succeed', () => {
    expect(chunkFailure(0)).toBe('retry');
    expect(chunkFailure(502)).toBe('retry');
    expect(chunkFailure(401)).toBe('retry');
    expect(chunkFailure(400)).toBe('drop-chunk');
    expect(chunkFailure(404)).toBe('drop-meeting');
  });
});
