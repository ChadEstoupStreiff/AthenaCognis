import { candidateIndexes, toHex } from './duplicates';

describe('duplicate check helpers', () => {
  it('writes digests as lowercase hex with leading zeros', () => {
    expect(toHex(new Uint8Array([0, 15, 255]).buffer)).toBe('000fff');
  });

  it('keeps only files whose size exists in the library', () => {
    expect(candidateIndexes([10, 20, 10, 30], [10, 30])).toEqual([0, 2, 3]);
    expect(candidateIndexes([10], [])).toEqual([]);
  });
});
