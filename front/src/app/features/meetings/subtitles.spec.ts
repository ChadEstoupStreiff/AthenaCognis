import type { MeetingSegment } from '../../core/meetings/meetings.api';
import { activeCues, cueTime, speakerKey, toSrt, toWebVtt } from './subtitles';

const LINES: MeetingSegment[] = [
  { start: 0, end: 2.5, text: ' Hello <all> ', speaker: 'SPEAKER_00' },
  { start: 2, end: 4, text: 'Hi', speaker: 'SPEAKER_01' },
  { start: 3, end: 5, text: 'Me too', speaker: null },
  { start: 6, end: 6, text: 'empty span', speaker: 'SPEAKER_00' },
];
const NAMES = { SPEAKER_00: 'Ada' };
const LABELS = ['SPEAKER_00', 'SPEAKER_01'];

describe('subtitles', () => {
  it('formats WebVTT and SRT timestamps', () => {
    expect(cueTime(3723.4567, '.')).toBe('01:02:03.457');
    expect(cueTime(0.05, ',')).toBe('00:00:00,050');
  });

  it('shows the lines spoken now, with name and color', () => {
    expect(activeCues(LINES, 2.2, new Set(), NAMES, LABELS)).toEqual([
      { start: 0, name: 'Ada', text: 'Hello <all>', color: 0 },
      { start: 2, name: 'Speaker 2', text: 'Hi', color: 1 },
    ]);
  });

  it('skips hidden speakers, unknown ones included', () => {
    const hidden = new Set(['SPEAKER_01', speakerKey(null)]);
    expect(activeCues(LINES, 3.5, hidden, NAMES, LABELS)).toEqual([]);
  });

  it('keeps the last two overlapping lines', () => {
    const crowd: MeetingSegment[] = [0, 1, 2].map((index) => ({
      start: index,
      end: 4,
      text: String(index),
      speaker: 'SPEAKER_01',
    }));
    const cues = activeCues(crowd, 2.5, new Set(), NAMES, LABELS);
    expect(cues.map((cue) => cue.text)).toEqual(['1', '2']);
  });

  it('writes WebVTT voices, escaped, without empty spans', () => {
    const vtt = toWebVtt(LINES, NAMES);
    expect(
      vtt.startsWith('WEBVTT\n\n00:00:00.000 --> 00:00:02.500\n<v Ada>Ada: Hello &lt;all&gt;'),
    ).toBe(true);
    expect(vtt).toContain('<v Unknown speaker>Unknown speaker: Me too');
    expect(vtt).not.toContain('empty span');
  });

  it('writes numbered SRT cues with speaker names', () => {
    expect(toSrt(LINES.slice(1, 2), NAMES)).toBe(
      '1\n00:00:02,000 --> 00:00:04,000\nSpeaker 2: Hi\n',
    );
  });
});
