import type { JobState, JobTask } from '@domain/contracts';
import { groupGenerationsByDay, recentGenerations } from './recent-generations';

/**
 * Build a generation task.
 *
 * @param file - Job key.
 * @param added - Queue date.
 * @param state - Run state.
 * @returns Task.
 */
function task(file: string, added: string, state: JobState = 'COMPLETED'): JobTask {
  return { file, added, state, completed: null, result: null, label: `Label ${file}` };
}

describe('recentGenerations', () => {
  it('keeps the latest run of each period, newest first', () => {
    const items = recentGenerations([
      task('daily/2026-11-19', '2026-11-20 08:00:00', 'FAILED'),
      task('weekly/2026-11-16', '2026-11-23 08:00:00'),
      task('daily/2026-11-19', '2026-11-20 09:00:00'),
    ]);
    expect(items.map((item) => [item.key, item.state])).toEqual([
      ['weekly/2026-11-16', 'COMPLETED'],
      ['daily/2026-11-19', 'COMPLETED'],
    ]);
    expect(items[0]).toMatchObject({
      span: 'weekly',
      day: '2026-11-16',
      label: 'Label weekly/2026-11-16',
    });
  });

  it('skips unknown keys and applies the limit', () => {
    const tasks = [
      task('yearly/2026-01-01', '2026-11-20 08:00:00'),
      task('daily/2026-11-18', '2026-11-19 08:00:00'),
      task('daily/2026-11-19', '2026-11-20 08:00:00'),
    ];
    expect(recentGenerations(tasks, 1).map((item) => item.key)).toEqual(['daily/2026-11-19']);
  });
});

describe('groupGenerationsByDay', () => {
  it('groups by queue day, keeping the order', () => {
    const items = recentGenerations([
      task('daily/2026-11-18', '2026-11-19 08:00:00'),
      task('daily/2026-11-19', '2026-11-20 08:00:00'),
      task('weekly/2026-11-16', '2026-11-20 09:00:00'),
    ]);
    expect(
      groupGenerationsByDay(items).map((group) => [group.day, group.items.map((item) => item.key)]),
    ).toEqual([
      ['2026-11-20', ['weekly/2026-11-16', 'daily/2026-11-19']],
      ['2026-11-19', ['daily/2026-11-18']],
    ]);
  });
});
