import { MEETING_SAMPLE_RATE, Resampler } from './pcm';

/** Audio sources of a recording. */
export type CaptureMode = 'mic' | 'mic-tab' | 'mic-device';

/** An audio input of this computer. */
export interface AudioInput {
  readonly deviceId: string;
  readonly label: string;
}

/** A running capture. */
export interface AudioCapture {
  /** Stop every track and close the audio graph. */
  stop(): Promise<void>;
}

/** Callbacks of a capture. */
export interface CaptureHandlers {
  /** Mono samples at 16 kHz, in order. */
  readonly onSamples: (samples: Float32Array) => void;
  /** The tab or device stopped ("Stop sharing" bar, unplugged): recording goes on with the mic. */
  readonly onExtraEnded: () => void;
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

/** Labels of loopback devices carrying the computer audio (BlackHole, Loopback, VB-Cable…). */
const LOOPBACK_LABEL = /blackhole|loopback|soundflower|vb-?cable|virtual|monitor of|stereo mix/i;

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
 * Open an audio input as is: no echo cancellation or noise suppression, which would erase the
 * computer audio it carries.
 *
 * @param deviceId - Device id.
 * @returns Stream.
 */
function audioDevice(deviceId: string): Promise<MediaStream> {
  return navigator.mediaDevices.getUserMedia({
    audio: {
      deviceId: { exact: deviceId },
      echoCancellation: false,
      noiseSuppression: false,
      autoGainControl: false,
    },
  });
}

/**
 * List the audio inputs, asking for the microphone once when the browser hides their names.
 *
 * @returns Inputs with a name.
 */
export async function listAudioInputs(): Promise<AudioInput[]> {
  let inputs = await audioInputs();
  if (inputs.every((input) => input.label === '')) {
    stopStreams([await microphone()]);
    inputs = await audioInputs();
  }
  return inputs.filter((input) => input.label !== '');
}

/**
 * Audio inputs as the browser lists them.
 *
 * @returns Inputs, names empty before the microphone permission.
 */
async function audioInputs(): Promise<AudioInput[]> {
  const devices = await navigator.mediaDevices.enumerateDevices();
  return devices
    .filter((device) => device.kind === 'audioinput' && device.deviceId !== '')
    .map((device) => ({ deviceId: device.deviceId, label: device.label }));
}

/**
 * Pick the input most likely carrying the computer audio.
 *
 * @param inputs - Audio inputs.
 * @param saved - Device chosen last time.
 * @returns Device id, null when none fits.
 */
export function guessComputerAudio(
  inputs: readonly AudioInput[],
  saved: string | null,
): string | null {
  if (saved !== null && inputs.some((input) => input.deviceId === saved)) {
    return saved;
  }
  return inputs.find((input) => LOOPBACK_LABEL.test(input.label))?.deviceId ?? null;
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
    throw new Error(
      'No tab audio shared: pick a tab and tick “Share tab audio” (Chrome or Edge; Firefox and Safari cannot share tab audio).',
    );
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

/** Opened sources of a capture, not yet wired to an audio graph. */
export interface CaptureSources {
  readonly streams: readonly MediaStream[];
  /** Audio track of the shared tab or device, besides the microphone. */
  readonly extraTrack: MediaStreamTrack | null;
}

/**
 * Open the sources of a recording. Call it first in a click handler, before any other await:
 * Firefox and Safari refuse getDisplayMedia once the user gesture is consumed.
 *
 * @param mode - Sources.
 * @param deviceId - Input carrying the computer audio ('mic-device' only).
 * @returns Opened streams.
 * @throws {Error} When 'mic-device' gets no device.
 */
export async function openSources(
  mode: CaptureMode,
  deviceId: string | null = null,
): Promise<CaptureSources> {
  if (mode === 'mic') {
    return { streams: [await microphone()], extraTrack: null };
  }
  if (mode === 'mic-device' && deviceId === null) {
    throw new Error('Pick the audio device carrying the computer audio.');
  }
  const extra = mode === 'mic-tab' ? await tabAudio() : await audioDevice(deviceId ?? '');
  try {
    return { streams: [await microphone(), extra], extraTrack: extra.getAudioTracks()[0] ?? null };
  } catch (error) {
    stopStreams([extra]);
    throw error;
  }
}

/**
 * Stop opened sources that will not be recorded.
 *
 * @param sources - Opened sources.
 */
export function closeSources(sources: CaptureSources): void {
  stopStreams(sources.streams);
}

/**
 * Record opened sources: the microphone, alone or mixed with a shared tab or audio device.
 *
 * @param sources - Sources from openSources (stopped when wiring fails).
 * @param handlers - Sample and tab-end callbacks.
 * @returns Running capture.
 */
export async function startCapture(
  sources: CaptureSources,
  handlers: CaptureHandlers,
): Promise<AudioCapture> {
  sources.extraTrack?.addEventListener('ended', handlers.onExtraEnded);
  try {
    return await wireCapture(sources.streams, handlers);
  } catch (error) {
    stopStreams(sources.streams);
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
