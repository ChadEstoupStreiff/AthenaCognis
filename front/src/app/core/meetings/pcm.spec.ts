import { ChunkFramer, Resampler, toInt16 } from './pcm';

describe('meeting PCM', () => {
  it('converts floats to clipped 16-bit samples', () => {
    expect([...toInt16(new Float32Array([0, 1, -1, 2, -2, 0.5]))]).toEqual([
      0, 32767, -32768, 32767, -32768, 16384,
    ]);
  });

  it('resamples across frames without gaps', () => {
    const resampler = new Resampler(48000, 16000);
    const ramp = Float32Array.from({ length: 12 }, (_, index) => index);
    const output = [...resampler.push(ramp.subarray(0, 7)), ...resampler.push(ramp.subarray(7))];
    expect(output).toEqual([0, 3, 6, 9]);
    expect(new Resampler(16000).push(ramp)).toBe(ramp);
  });

  it('interpolates between frames when upsampling', () => {
    const resampler = new Resampler(8000, 16000);
    const output = [
      ...resampler.push(Float32Array.from([0, 2])),
      ...resampler.push(Float32Array.from([4, 6])),
    ];
    expect(output).toEqual([0, 1, 2, 3, 4, 5]);
  });

  it('cuts frames into fixed chunks across pushes', () => {
    const framer = new ChunkFramer(4);
    expect(framer.push(new Float32Array([0.5, 0.5, 0.5]))).toEqual([]);
    const chunks = framer.push(new Float32Array([0.5, 1, 1, 1, 1, 0]));
    expect(chunks.map((chunk) => [...chunk])).toEqual([
      [16384, 16384, 16384, 16384],
      [32767, 32767, 32767, 32767],
    ]);
    expect([...(framer.flush() ?? [])]).toEqual([0]);
    expect(framer.flush()).toBeNull();
  });
});
