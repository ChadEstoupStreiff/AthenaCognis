import { describe, expect, it } from 'vitest';
import type { MeetingDetail } from '../../core/meetings/meetings.api';
import { roleLine, speakerNames, todoProgress, transcriptStart } from './link-preview-model';

const CONTACT = { id: '1', name: 'Ann', email: null, phone: null, company: null, role: null };

describe('link preview model', () => {
  it('joins role and company', () => {
    expect(roleLine({ ...CONTACT, role: 'CTO', company: 'Acme' })).toBe('CTO · Acme');
    expect(roleLine(CONTACT)).toBe('Person');
  });

  it('counts to-dos and lists open ones first', () => {
    const progress = todoProgress({
      name: 'P',
      description: '',
      color: '',
      notes: '',
      todo: [
        { done: true, task: 'a' },
        { done: false, task: 'b' },
      ],
    });
    expect(progress).toMatchObject({ done: 1, total: 2, percent: 50 });
    expect(progress.shown[0]?.task).toBe('b');
  });

  it('names transcript speakers', () => {
    const meeting = {
      speakers: { S1: 'Ann', S2: '' },
      segments: [{ start: 0, end: 1, text: 'Hello', speaker: 'S1' }],
    } as unknown as MeetingDetail;
    expect(transcriptStart(meeting)).toEqual([{ speaker: 'Ann', text: 'Hello' }]);
    expect(speakerNames(meeting)).toEqual(['Ann']);
  });
});
