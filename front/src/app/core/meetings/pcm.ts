/** Sample rate of meeting audio (Whisper's rate). */
export const MEETING_SAMPLE_RATE = 16000;
/** Seconds of audio per chunk saved in the browser and sent to the server. */
export const CHUNK_SECONDS = 2;
/** Samples per chunk. */
export const CHUNK_SAMPLES = MEETING_SAMPLE_RATE * CHUNK_SECONDS;

const INT16_MAX = 0x7fff;
const INT16_MIN = -0x8000;

/**
 * Convert float samples in [-1, 1] to signed 16-bit PCM (clipped).
 *
 * @param samples - Float samples.
 * @returns 16-bit samples.
 */
export function toInt16(samples: Float32Array): Int16Array {
  const output = new Int16Array(samples.length);
  for (let index = 0; index < samples.length; index++) {
    const value = Math.max(-1, Math.min(1, samples[index] ?? 0));
    output[index] = value < 0 ? Math.round(value * -INT16_MIN) : Math.round(value * INT16_MAX);
  }
  return output;
}

/** Streaming linear resampler (keeps its position across frames). */
export class Resampler {
  private readonly step: number;
  private position = 0;
  private last = 0;

  /**
   * Create a resampler.
   *
   * @param fromRate - Input sample rate.
   * @param toRate - Output sample rate.
   */
  constructor(fromRate: number, toRate: number = MEETING_SAMPLE_RATE) {
    this.step = fromRate / toRate;
  }

  /**
   * Resample the next frame.
   *
   * @param input - Input samples.
   * @returns Output samples.
   */
  push(input: Float32Array): Float32Array {
    if (this.step === 1) {
      return input;
    }
    const output: number[] = [];
    // Position is relative to the frame start; -1 is the last sample of the previous frame.
    while (this.position < input.length - 1) {
      const index = Math.floor(this.position);
      const fraction = this.position - index;
      const before = index < 0 ? this.last : (input[index] ?? 0);
      const after = input[index + 1] ?? 0;
      output.push(before + (after - before) * fraction);
      this.position += this.step;
    }
    this.position -= input.length;
    this.last = input[input.length - 1] ?? this.last;
    return Float32Array.from(output);
  }
}

/** Cuts a stream of float frames into fixed-size 16-bit chunks. */
export class ChunkFramer {
  private readonly size: number;
  private buffer: Float32Array;
  private filled = 0;

  /**
   * Create a framer.
   *
   * @param size - Samples per chunk.
   */
  constructor(size: number = CHUNK_SAMPLES) {
    this.size = size;
    this.buffer = new Float32Array(size);
  }

  /**
   * Add samples and get the chunks they complete.
   *
   * @param samples - New samples.
   * @returns Complete chunks, oldest first.
   */
  push(samples: Float32Array): Int16Array[] {
    const chunks: Int16Array[] = [];
    let offset = 0;
    while (offset < samples.length) {
      const count = Math.min(this.size - this.filled, samples.length - offset);
      this.buffer.set(samples.subarray(offset, offset + count), this.filled);
      this.filled += count;
      offset += count;
      if (this.filled === this.size) {
        chunks.push(toInt16(this.buffer));
        this.buffer = new Float32Array(this.size);
        this.filled = 0;
      }
    }
    return chunks;
  }

  /**
   * Take the incomplete last chunk (end of recording).
   *
   * @returns The remaining samples, `null` when empty.
   */
  flush(): Int16Array | null {
    if (this.filled === 0) {
      return null;
    }
    const rest = toInt16(this.buffer.subarray(0, this.filled));
    this.buffer = new Float32Array(this.size);
    this.filled = 0;
    return rest;
  }
}
