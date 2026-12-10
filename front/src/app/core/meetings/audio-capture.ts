import { MEETING_SAMPLE_RATE, Resampler } from './pcm';

/** Audio sources of a recording. */
export type CaptureMode = 'mic' | 'mic-tab';

/** A running capture. */
export interface AudioCapture {
  /** Stop every track and close the audio graph. */
  stop(): Promise<void>;
}

/** Callbacks of a capture. */
export interface CaptureHandlers {
  /** Mono samples at 16 kHz, in order. */
  readonly onSamples: (samples: Float32Array) => void;
  /** The shared tab stopped (the "Stop sharing" bar): recording goes on with the mic only. */
  readonly onTabEnded: () => void;
}

/** Worklet copying mono input frames to the main thread. */
const WORKLET_SOURCE = `
class MeetingTap extends AudioWorkletProcessor {
  process(inputs) {
    const channel = inputs[0] && inputs[0][0];
    if (channel && channel.length) {
      this.port.postMessage(channel.slice(0));
    }
    return true;
  }
}
registerProcessor('meeting-tap', MeetingTap);
`;
const WORKLET_NAME = 'meeting-tap';

/**
 * Whether this browser can share a tab with its audio.
 *
 * @returns True when getDisplayMedia exists (Chrome and Edge share tab audio).
 */
export function canShareTabAudio(): boolean {
  const devices = navigator.mediaDevices as MediaDevices | undefined;
  return typeof devices?.getDisplayMedia === 'function';
}

/**
 * Ask for the microphone (echo cancellation keeps the speakers out of it).
 *
 * @returns Stream.
 */
function microphone(): Promise<MediaStream> {
  return navigator.mediaDevices.getUserMedia({
    audio: { echoCancellation: true, noiseSuppression: true, channelCount: 1 },
  });
}

/**
 * Ask for a tab with its audio (Chrome needs video too; it is ignored).
 *
 * @returns Stream holding an audio track.
 * @throws {Error} When the user shared no audio.
 */
async function tabAudio(): Promise<MediaStream> {
  const stream = await navigator.mediaDevices.getDisplayMedia({ video: true, audio: true });
  if (stream.getAudioTracks().length === 0) {
    stream.getTracks().forEach((track) => {
      track.stop();
    });
    throw new Error('No tab audio shared: pick a tab and tick “Share tab audio”.');
  }
  return stream;
}

/**
 * Connect streams to a worklet that sums them into one mono signal.
 *
 * @param context - Audio context.
 * @param streams - Sources.
 * @returns The worklet node.
 */
async function tapStreams(
  context: AudioContext,
  streams: readonly MediaStream[],
): Promise<AudioWorkletNode> {
  const url = URL.createObjectURL(new Blob([WORKLET_SOURCE], { type: 'text/javascript' }));
  try {
    await context.audioWorklet.addModule(url);
  } finally {
    URL.revokeObjectURL(url);
  }
  const node = new AudioWorkletNode(context, WORKLET_NAME, {
    channelCount: 1,
    channelCountMode: 'explicit',
    channelInterpretation: 'speakers',
  });
  for (const stream of streams) {
    context.createMediaStreamSource(stream).connect(node);
  }
  // A muted sink keeps the graph pulling audio in every browser.
  const sink = context.createGain();
  sink.gain.value = 0;
  node.connect(sink).connect(context.destination);
  return node;
}

/**
 * Tap streams in a 16 kHz context, or at the device rate when the browser refuses to mix rates
 * (Firefox); the samples are then resampled in JavaScript.
 *
 * @param streams - Sources.
 * @returns Context and worklet node.
 */
async function openTap(
  streams: readonly MediaStream[],
): Promise<{ context: AudioContext; node: AudioWorkletNode }> {
  const context = new AudioContext({ sampleRate: MEETING_SAMPLE_RATE });
  try {
    return { context, node: await tapStreams(context, streams) };
  } catch (error) {
    await context.close();
    if (!(error instanceof DOMException) || error.name !== 'NotSupportedError') {
      throw error;
    }
  }
  const native = new AudioContext();
  return { context: native, node: await tapStreams(native, streams) };
}

/**
 * Stop every track of some streams.
 *
 * @param streams - Streams.
 */
function stopStreams(streams: readonly MediaStream[]): void {
  for (const stream of streams) {
    stream.getTracks().forEach((track) => {
      track.stop();
    });
  }
}

/**
 * Record the microphone, or the microphone mixed with a shared tab.
 *
 * @param mode - Sources.
 * @param handlers - Sample and tab-end callbacks.
 * @returns Running capture.
 */
export async function startCapture(
  mode: CaptureMode,
  handlers: CaptureHandlers,
): Promise<AudioCapture> {
  const streams = [await microphone()];
  try {
    if (mode === 'mic-tab') {
      const tab = await tabAudio();
      tab.getAudioTracks()[0]?.addEventListener('ended', handlers.onTabEnded);
      streams.push(tab);
    }
    return await wireCapture(streams, handlers);
  } catch (error) {
    stopStreams(streams);
    throw error;
  }
}

/**
 * Build the audio graph of opened streams.
 *
 * @param streams - Opened streams.
 * @param handlers - Callbacks.
 * @returns Running capture.
 */
async function wireCapture(
  streams: readonly MediaStream[],
  handlers: CaptureHandlers,
): Promise<AudioCapture> {
  const { context, node } = await openTap(streams);
  const resampler = new Resampler(context.sampleRate);
  node.port.onmessage = (event: MessageEvent<Float32Array>): void => {
    handlers.onSamples(resampler.push(event.data));
  };
  if (context.state === 'suspended') {
    await context.resume();
  }
  return {
    stop: async (): Promise<void> => {
      node.port.onmessage = null;
      node.disconnect();
      stopStreams(streams);
      await context.close();
    },
  };
}
