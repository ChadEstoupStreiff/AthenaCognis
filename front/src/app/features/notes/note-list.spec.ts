import { describe, expect, it } from 'vitest';
import { filterNotes, groupNotesByDay, filterPinnedNotes } from './note-list';

const OLD = '/shared/2026-10-01/notes/meeting.md';
const NEW_A = '/shared/2026-11-25/notes/2026-11-25_09-00-00.md';
const NEW_B = '/shared/2026-11-25/notes/2026-11-25_14-30-00.md';
const IDEAS = '/shared/2026-11-03/notes/Project Ideas.md';

describe('filterNotes', () => {
  it('keeps everything for an empty query', () => {
    expect(filterNotes([OLD, IDEAS], '  ')).toEqual([OLD, IDEAS]);
  });

  it('matches name words case-insensitively', () => {
    expect(filterNotes([OLD, IDEAS, NEW_A], 'project IDEAS')).toEqual([IDEAS]);
  });

  it('matches the day', () => {
    expect(filterNotes([OLD, IDEAS, NEW_A], '2026-10')).toEqual([OLD]);
  });

  it('requires every word', () => {
    expect(filterNotes([OLD, IDEAS], 'meeting ideas')).toEqual([]);
  });
});

describe('groupNotesByDay', () => {
  it('sorts days and names newest first', () => {
    expect(groupNotesByDay([OLD, NEW_A, IDEAS, NEW_B])).toEqual([
      { day: '2026-11-25', paths: [NEW_B, NEW_A] },
      { day: '2026-11-03', paths: [IDEAS] },
      { day: '2026-10-01', paths: [OLD] },
    ]);
  });
});

describe('filterPinnedNotes', () => {
  it('keeps Markdown files of any folder, sorted by name', () => {
    const upload = '/shared/2026-11-03/uploads/a.md';
    const image = '/shared/2026-11-03/notes/b.png';
    expect(filterPinnedNotes([OLD, NEW_A, IDEAS, upload, image, '/shared/x.md'], '')).toEqual([
      NEW_A,
      upload,
      OLD,
      IDEAS,
    ]);
  });

  it('applies the search', () => {
    expect(filterPinnedNotes(new Set([OLD, IDEAS]), 'ideas')).toEqual([IDEAS]);
  });
});
