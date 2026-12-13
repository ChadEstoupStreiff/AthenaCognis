import { vi } from 'vitest';

import { guessComputerAudio, openSources } from './audio-capture';

/**
 * Fake stream holding the given track kinds.
 *
 * @param kinds - Kinds of its tracks.
 * @returns Stream.
 */
function fakeStream(kinds: readonly string[]): MediaStream {
  const tracks = kinds.map((kind) => ({ kind, stop: vi.fn(), addEventListener: vi.fn() }));
  return {
    getTracks: () => tracks,
    getAudioTracks: () => tracks.filter((track) => track.kind === 'audio'),
  } as unknown as MediaStream;
}

describe('openSources', () => {
  let calls: string[];
  let displayKinds: string[];

  beforeEach(() => {
    calls = [];
    displayKinds = ['video', 'audio'];
    Object.defineProperty(navigator, 'mediaDevices', {
      configurable: true,
      value: {
        getDisplayMedia: vi.fn(() => {
          calls.push('tab');
          return Promise.resolve(fakeStream(displayKinds));
        }),
        getUserMedia: vi.fn((constraints: { audio: { deviceId?: unknown } }) => {
          calls.push(constraints.audio.deviceId === undefined ? 'mic' : 'device');
          return Promise.resolve(fakeStream(['audio']));
        }),
      },
    });
  });

  it('asks for the tab synchronously, before the microphone prompt', async () => {
    const pending = openSources('mic-tab');
    // Firefox and Safari need getDisplayMedia inside the click: no await before it.
    expect(calls).toEqual(['tab']);
    const sources = await pending;
    expect(calls).toEqual(['tab', 'mic']);
    expect(sources.streams).toHaveLength(2);
    expect(sources.extraTrack).not.toBeNull();
  });

  it('fails without the microphone prompt when the tab shares no audio', async () => {
    displayKinds = ['video'];
    await expect(openSources('mic-tab')).rejects.toThrow(/No tab audio shared/);
    expect(calls).toEqual(['tab']);
  });

  it('opens only the microphone in mic mode', async () => {
    const sources = await openSources('mic');
    expect(calls).toEqual(['mic']);
    expect(sources.extraTrack).toBeNull();
  });

  it('opens the chosen device and the microphone in mic-device mode', async () => {
    const sources = await openSources('mic-device', 'blackhole-id');
    expect(calls).toEqual(['device', 'mic']);
    expect(sources.streams).toHaveLength(2);
    expect(sources.extraTrack).not.toBeNull();
  });

  it('refuses mic-device without a device', async () => {
    await expect(openSources('mic-device')).rejects.toThrow(/Pick the audio device/);
    expect(calls).toEqual([]);
  });
});

describe('guessComputerAudio', () => {
  const inputs = [
    { deviceId: 'mic', label: 'MacBook Pro Microphone' },
    { deviceId: 'bh', label: 'BlackHole 2ch (Virtual)' },
  ];

  it('prefers the device saved last time', () => {
    expect(guessComputerAudio(inputs, 'mic')).toBe('mic');
  });

  it('falls back to a loopback device by name', () => {
    expect(guessComputerAudio(inputs, 'unplugged')).toBe('bh');
  });

  it('gives null when no device fits', () => {
    expect(guessComputerAudio(inputs.slice(0, 1), null)).toBeNull();
  });
});
