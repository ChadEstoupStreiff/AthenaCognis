import type { TaskDetail } from '@domain/contracts';
import {
  blockersOf,
  cardInlineFields,
  columnSwaps,
  dependentsOf,
  type DueBadge,
  dueBadge,
  dueTone,
  matchesFilters,
  overdueCount,
  placeholderColumnCount,
  timelineGroups,
  toUpsert,
  visibleColumnCount,
} from './work-model';

const task = (id: string, patch: Partial<TaskDetail> = {}): TaskDetail => ({
  id,
  title: id,
  description: null,
  start_date: null,
  end_date: null,
  completed: null,
  priority: 1,
  dependencies: [],
  projects: [],
  tags: [],
  files: [],
  calendars: [],
  contacts: [],
  ...patch,
});

describe('work model', () => {
  it('filters tasks', () => {
    const filters = { projects: ['P'], tags: [], priorities: [], showDone: false };
    expect(matchesFilters(task('a', { projects: ['P'] }), filters)).toBe(true);
    expect(matchesFilters(task('b'), filters)).toBe(false);
    expect(matchesFilters(task('c', { projects: ['P'], completed: '2026-01-01' }), filters)).toBe(
      false,
    );
  });

  it('finds blockers and dependents', () => {
    const a = task('a');
    const b = task('b', { dependencies: ['a'] });
    const c = task('c', { dependencies: ['b'] });
    const byId = new Map([a, b, c].map((item) => [item.id, item]));
    expect(blockersOf(c, byId).map((item) => item.id)).toEqual(['b']);
    expect([...dependentsOf('a', [a, b, c])].sort()).toEqual(['b', 'c']);
  });

  it('groups the timeline', () => {
    const groups = timelineGroups(
      [
        task('x', { end_date: '2026-10-10T00:00:00' }),
        task('y', { end_date: '2026-10-14T00:00:00' }),
      ],
      new Date(2026, 9, 14),
    );
    expect(groups.map((group) => [group.label, group.tone])).toEqual([
      ['4 day(s) overdue', 'overdue'],
      ['Today', 'today'],
    ]);
  });

  it('grades due tones at the boundaries', () => {
    expect([-1, 0, 1, 2, 7, 8].map(dueTone)).toEqual([
      'overdue',
      'today',
      'soon',
      'week',
      'week',
      'later',
    ]);
  });

  it('builds card due badges', () => {
    const today = new Date(2026, 9, 14);
    const badge = (end_date: string | null, completed: string | null = null): DueBadge | null =>
      dueBadge(task('t', { end_date, completed }), today);
    expect(badge(null)).toBeNull();
    expect(badge('2026-10-11T00:00:00')).toEqual({
      label: '3d overdue',
      tone: 'overdue',
      date: '2026-10-11',
    });
    expect(badge('2026-10-14T00:00:00')?.label).toBe('Today');
    expect(badge('2026-10-15T00:00:00')?.label).toBe('Tomorrow');
    expect(badge('2026-10-19T00:00:00')).toMatchObject({ label: 'In 5d', tone: 'week' });
    expect(badge('2026-10-30T00:00:00')).toMatchObject({ label: '2026-10-30', tone: 'later' });
    expect(badge('2026-10-01T00:00:00', '2026-10-02')).toMatchObject({
      label: '2026-10-01',
      tone: 'done',
    });
  });

  it('counts open overdue tasks', () => {
    const today = new Date(2026, 9, 14);
    const tasks = [
      task('a', { end_date: '2026-10-01T00:00:00' }),
      task('b', { end_date: '2026-10-01T00:00:00', completed: '2026-10-02' }),
      task('c', { end_date: '2026-10-14T00:00:00' }),
      task('d'),
    ];
    expect(overdueCount(tasks, today)).toBe(1);
  });

  it('keeps relations on full replacement', () => {
    expect(toUpsert(task('a', { files: ['/f'] }), { title: 'New' })).toMatchObject({
      title: 'New',
      files: ['/f'],
    });
  });

  it('plans column swaps', () => {
    expect(columnSwaps(0, 2)).toEqual(['right', 'right']);
    expect(columnSwaps(3, 1)).toEqual(['left', 'left']);
  });

  it('reads the card inline fields', () => {
    expect([...cardInlineFields(undefined)]).toEqual(['projects', 'tags', 'people']);
    expect([...cardInlineFields('files')]).toEqual(['projects', 'tags', 'people']);
    expect([...cardInlineFields(['files', 'bogus', 'tags'])]).toEqual(['tags', 'files']);
    expect([...cardInlineFields([])]).toEqual([]);
  });

  it('limits the visible columns', () => {
    expect(visibleColumnCount(6, 5)).toBe(5);
    expect(visibleColumnCount(6, 3)).toBe(4);
    expect(visibleColumnCount(4, 9)).toBe(4);
    expect(visibleColumnCount(0, 9)).toBe(4);
    expect(visibleColumnCount(99, 20)).toBe(12);
    expect(visibleColumnCount(Number.NaN, 9)).toBe(6);
    expect(visibleColumnCount(6, 0)).toBe(4);
  });

  it('fills a small board with placeholders up to the add button', () => {
    expect(placeholderColumnCount(4, 0)).toBe(3);
    expect(placeholderColumnCount(4, 2)).toBe(1);
    expect(placeholderColumnCount(4, 3)).toBe(0);
    expect(placeholderColumnCount(4, 4)).toBe(0);
    expect(placeholderColumnCount(5, 5)).toBe(0);
  });
});
