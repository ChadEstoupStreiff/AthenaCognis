import type { MeetingSegment } from '../../core/meetings/meetings.api';
import {
  displayNames,
  formatClock,
  highlightRefs,
  isMeetingProject,
  resolveRefs,
  speakerIndex,
  speakerLabels,
  speakerName,
  speakerRuns,
  timeLeft,
  within,
} from './meeting-view';

const SEGMENTS: MeetingSegment[] = [
  { start: 0, end: 2, text: 'Hi', speaker: 'SPEAKER_01' },
  { start: 2, end: 4, text: 'Hello', speaker: 'SPEAKER_00' },
  { start: 4, end: 6, text: 'Again', speaker: 'SPEAKER_01' },
  { start: 7, end: 8, text: '?', speaker: null },
];

describe('meeting view helpers', () => {
  it('formats clock positions', () => {
    expect(formatClock(0)).toBe('0:00');
    expect(formatClock(65.9)).toBe('1:05');
    expect(formatClock(3725)).toBe('1:02:05');
  });

  it('names speakers like the saved Markdown', () => {
    expect(speakerName('SPEAKER_00', {})).toBe('Speaker 1');
    expect(speakerName('SPEAKER_01', { SPEAKER_01: ' Ana ' })).toBe('Ana');
    expect(speakerName('SPEAKER_01', { SPEAKER_01: '  ' })).toBe('Speaker 2');
    expect(speakerName(null, {})).toBe('Unknown speaker');
  });

  it('lists speakers in order of appearance', () => {
    const labels = speakerLabels(SEGMENTS);
    expect(labels).toEqual(['SPEAKER_01', 'SPEAKER_00']);
    expect(speakerIndex('SPEAKER_00', labels)).toBe(1);
    expect(speakerIndex(null, labels)).toBe(-1);
  });

  it('finds the Meeting project whatever its emoji', () => {
    expect(isMeetingProject('🗣️ Meeting')).toBe(true);
    expect(isMeetingProject('meeting')).toBe(true);
    expect(isMeetingProject('Meetings')).toBe(false);
  });

  it('merges consecutive lines of a speaker into turns', () => {
    const lines: MeetingSegment[] = [
      { start: 0, end: 1, text: 'A', speaker: 'S0' },
      { start: 1, end: 2, text: 'B', speaker: 'S0' },
      { start: 2, end: 3, text: 'C', speaker: 'S1' },
      { start: 3, end: 4, text: 'D', speaker: 'S0' },
    ];
    expect(speakerRuns(lines)).toEqual([
      { speaker: 'S0', start: 0, end: 2, text: 'A B', first: 0 },
      { speaker: 'S1', start: 2, end: 3, text: 'C', first: 2 },
      { speaker: 'S0', start: 3, end: 4, text: 'D', first: 3 },
    ]);
    expect(speakerRuns([])).toEqual([]);
  });

  it('tells whether a position is inside a span', () => {
    expect(within(1, { start: 1, end: 2 })).toBe(true);
    expect(within(2, { start: 1, end: 2 })).toBe(false);
  });

  it('describes the time left', () => {
    expect(timeLeft(null)).toBe('estimating time left…');
    expect(timeLeft(42)).toBe('less than a minute left');
    expect(timeLeft(185)).toBe('about 3 min left');
    expect(timeLeft(3900)).toBe('about 1 h 05 min left');
  });
});

describe('speaker references', () => {
  it('shows given names over guesses, guesses with a question mark', () => {
    const guesses = {
      SPEAKER_00: { name: 'Ada', evidence: "I'm Ada" },
      SPEAKER_01: { name: 'Bob', evidence: '' },
    };
    expect(displayNames({ SPEAKER_01: 'Robert', SPEAKER_02: ' ' }, guesses)).toEqual({
      SPEAKER_00: 'Ada?',
      SPEAKER_01: 'Robert',
    });
  });

  it('replaces references with current names or defaults', () => {
    const text = '- [ ] **{{SPEAKER_00}}**: call {{SPEAKER_01}}';
    expect(resolveRefs(text, { SPEAKER_00: 'Ada?' })).toBe('- [ ] **Ada?**: call Speaker 2');
  });

  it('highlights references as bold names in the speaker color, escaped', () => {
    const html = highlightRefs('{{SPEAKER_01}} and {{SPEAKER_05}}', { SPEAKER_01: 'A<b>' }, [
      'SPEAKER_00',
      'SPEAKER_01',
    ]);
    expect(html).toBe(
      '<strong class="speaker-ref" data-color="1">A&lt;b&gt;</strong> and ' +
        '<strong class="speaker-ref" data-color="-1">Speaker 6</strong>',
    );
  });
});
