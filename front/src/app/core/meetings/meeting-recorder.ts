import { computed, effect, inject, Injectable, signal } from '@angular/core';
import {
  type AudioCapture,
  type CaptureMode,
  type CaptureSources,
  closeSources,
  openSources,
  startCapture,
} from './audio-capture';
import { ChunkSender } from './chunk-sender';
import { MeetingsApi } from './meetings.api';
import { ChunkFramer } from './pcm';
import { RecordingState } from './recording-state';

/** Recorder state. */
export type RecorderState = 'idle' | 'starting' | 'recording' | 'stopping';

const TICK_MS = 1000;
const MS_PER_SECOND = 1000;

/**
 * Records one meeting at a time, from any page: audio is cut into 2 s chunks, each saved in the
 * browser before it is sent (see {@link ChunkSender}).
 */
@Injectable({ providedIn: 'root' })
export class MeetingRecorder {
  private readonly api = inject(MeetingsApi);
  private readonly sender = inject(ChunkSender);
  private capture: AudioCapture | null = null;
  private framer = new ChunkFramer();
  private sequence = 0;
  private wakeLock: WakeLockSentinel | null = null;
  private timer: ReturnType<typeof setInterval> | null = null;
  private startedAt = 0;

  /** Meeting being recorded. */
  readonly meetingId = signal<string | null>(null);
  readonly state = signal<RecorderState>('idle');
  readonly mode = signal<CaptureMode>('mic');
  /** Seconds recorded in this session. */
  readonly elapsed = signal(0);
  /** Message shown when the shared tab stopped or saving audio failed. */
  readonly notice = signal<string | null>(null);
  /** A recording is starting, running or finishing. */
  readonly active = computed(() => this.state() !== 'idle');

  /** Keep the screen awake again when the page shows; publish the state to the shell. */
  constructor() {
    const shared = inject(RecordingState);
    effect(() => {
      shared.active.set(this.active());
    });
    document.addEventListener('visibilitychange', () => {
      if (document.visibilityState === 'visible' && this.state() === 'recording') {
        void this.keepAwake();
      }
    });
  }

  /**
   * Start a new meeting.
   *
   * @param mode - Microphone only, or with a shared tab or an audio device.
   * @param deviceId - Input carrying the computer audio ('mic-device' only).
   * @returns Meeting id.
   */
  async start(mode: CaptureMode, deviceId: string | null = null): Promise<string> {
    this.ensureIdle();
    this.state.set('starting');
    const sources = await this.open(mode, deviceId);
    try {
      const meeting = await this.api.create();
      await this.begin(meeting.id, 0, mode, sources);
      return meeting.id;
    } catch (error) {
      closeSources(sources);
      this.reset();
      throw error;
    }
  }

  /**
   * Continue an interrupted meeting after the audio it already has.
   *
   * @param meetingId - Meeting id.
   * @param mode - Sources.
   * @param deviceId - Input carrying the computer audio ('mic-device' only).
   */
  async resume(
    meetingId: string,
    mode: CaptureMode,
    deviceId: string | null = null,
  ): Promise<void> {
    this.ensureIdle();
    this.state.set('starting');
    const sources = await this.open(mode, deviceId);
    try {
      const highest = await this.sender.highestUnsent(meetingId);
      const meeting = await this.api.resume(meetingId);
      await this.begin(meetingId, Math.max(meeting.next_chunk, highest + 1), mode, sources);
    } catch (error) {
      closeSources(sources);
      this.reset();
      throw error;
    }
  }

  /** Stop recording, wait until every chunk reached the server, then queue the final pass. */
  async stop(): Promise<void> {
    const meetingId = this.meetingId();
    if (meetingId === null || this.state() !== 'recording') {
      return;
    }
    this.state.set('stopping');
    await this.capture?.stop();
    this.capture = null;
    const rest = this.framer.flush();
    if (rest !== null) {
      await this.save(meetingId, rest);
    }
    this.stopTimers();
    try {
      await this.finish(meetingId);
    } finally {
      this.reset();
    }
  }

  /**
   * Send the audio left in the browser, then queue the final pass (interrupted meetings).
   *
   * @param meetingId - Meeting id.
   */
  async finish(meetingId: string): Promise<void> {
    await this.sender.waitUntilSent(meetingId);
    await this.api.stop(meetingId);
  }

  /**
   * Open the sources before any other await, while the click still counts as a user gesture.
   *
   * @param mode - Sources.
   * @param deviceId - Input carrying the computer audio ('mic-device' only).
   * @returns Opened sources.
   */
  private async open(mode: CaptureMode, deviceId: string | null): Promise<CaptureSources> {
    try {
      return await openSources(mode, deviceId);
    } catch (error) {
      this.reset();
      throw error;
    }
  }

  /**
   * Wire the opened sources and start cutting chunks.
   *
   * @param meetingId - Meeting id.
   * @param firstSequence - Number of the first chunk.
   * @param mode - Sources.
   * @param sources - Opened sources.
   */
  private async begin(
    meetingId: string,
    firstSequence: number,
    mode: CaptureMode,
    sources: CaptureSources,
  ): Promise<void> {
    this.framer = new ChunkFramer();
    this.sequence = firstSequence;
    this.meetingId.set(meetingId);
    this.mode.set(mode);
    this.notice.set(null);
    this.capture = await startCapture(sources, {
      onSamples: (samples) => {
        for (const chunk of this.framer.push(samples)) {
          void this.save(meetingId, chunk);
        }
      },
      onExtraEnded: () => {
        this.notice.set(
          `${mode === 'mic-tab' ? 'Tab sharing' : 'Audio device'} stopped: recording continues with the microphone only.`,
        );
      },
    });
    this.state.set('recording');
    this.startedAt = Date.now();
    this.elapsed.set(0);
    this.timer = setInterval(() => {
      this.elapsed.set(Math.floor((Date.now() - this.startedAt) / MS_PER_SECOND));
    }, TICK_MS);
    await this.keepAwake();
  }

  /**
   * Save one chunk durably and queue it.
   *
   * @param meetingId - Meeting id.
   * @param chunk - PCM samples.
   */
  private async save(meetingId: string, chunk: Int16Array): Promise<void> {
    const sequence = this.sequence++;
    const data = chunk.buffer.slice(chunk.byteOffset, chunk.byteOffset + chunk.byteLength);
    try {
      await this.sender.enqueue({ meetingId, sequence, data: data as ArrayBuffer });
    } catch {
      this.notice.set('This browser could not save audio (storage full or blocked).');
    }
  }

  /** Keep the screen on (phones lock and suspend the microphone otherwise). */
  private async keepAwake(): Promise<void> {
    if (!('wakeLock' in navigator) || this.wakeLock !== null) {
      return;
    }
    try {
      this.wakeLock = await navigator.wakeLock.request('screen');
      this.wakeLock.addEventListener('release', () => {
        this.wakeLock = null;
      });
    } catch {
      this.wakeLock = null;
    }
  }

  /**
   * Refuse a second recording.
   *
   * @throws {Error} When a recording runs.
   */
  private ensureIdle(): void {
    if (this.active()) {
      throw new Error('A meeting is already being recorded.');
    }
  }

  /** Stop the clock and release the screen. */
  private stopTimers(): void {
    if (this.timer !== null) {
      clearInterval(this.timer);
      this.timer = null;
    }
    void this.wakeLock?.release();
    this.wakeLock = null;
  }

  /** Back to idle. */
  private reset(): void {
    void this.capture?.stop();
    this.capture = null;
    this.stopTimers();
    this.meetingId.set(null);
    this.state.set('idle');
  }
}
