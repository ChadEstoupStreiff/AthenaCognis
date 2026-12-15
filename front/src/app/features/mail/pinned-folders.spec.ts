import type { MailFolder } from '@domain/contracts';
import { SHARED_ACCOUNT } from './folder-tree';
import {
  isPinned,
  parsePins,
  pinnedRows,
  removePins,
  renamePins,
  togglePin,
} from './pinned-folders';

/**
 * Build a folder.
 *
 * @param name - Server name ("/" separated).
 * @param accountId - Account.
 * @returns Folder.
 */
function folder(name: string, accountId = 'a'): MailFolder {
  return { account_id: accountId, name, path: name.split('/'), unread: 1, total: 2 };
}

describe('parsePins', () => {
  it('keeps valid pins and ignores broken values', () => {
    expect(parsePins('[{"accountId":"a","name":"X"},{"name":3},null]')).toEqual([
      { accountId: 'a', name: 'X' },
    ]);
    expect(parsePins('{"accountId":"a"}')).toEqual([]);
    expect(parsePins('not json')).toEqual([]);
    expect(parsePins(null)).toEqual([]);
  });
});

describe('togglePin', () => {
  it('pins at the end, then unpins', () => {
    const pins = togglePin([{ accountId: 'a', name: 'X' }], folder('Y'));
    expect(pins).toEqual([
      { accountId: 'a', name: 'X' },
      { accountId: 'a', name: 'Y' },
    ]);
    expect(isPinned(pins, folder('Y'))).toBe(true);
    expect(isPinned(pins, folder('Y', 'b'))).toBe(false);
    expect(togglePin(pins, folder('X'))).toEqual([{ accountId: 'a', name: 'Y' }]);
  });
});

describe('renamePins / removePins', () => {
  const pins = [
    { accountId: 'a', name: 'Projects' },
    { accountId: 'a', name: 'Projects/ACME' },
    { accountId: 'a', name: 'ProjectsOld' },
    { accountId: 'b', name: 'Projects' },
  ];

  it('renames the folder and its subfolders of that account only', () => {
    expect(renamePins(pins, 'a', 'Projects', 'Work')).toEqual([
      { accountId: 'a', name: 'Work' },
      { accountId: 'a', name: 'Work/ACME' },
      { accountId: 'a', name: 'ProjectsOld' },
      { accountId: 'b', name: 'Projects' },
    ]);
  });

  it('drops the folder and its subfolders of that account only', () => {
    expect(removePins(pins, 'a', 'Projects')).toEqual([
      { accountId: 'a', name: 'ProjectsOld' },
      { accountId: 'b', name: 'Projects' },
    ]);
  });
});

describe('pinnedRows', () => {
  it('lists shown pinned folders in pin order with their full path', () => {
    const folders = [folder('Projects/ACME'), folder('Archive'), folder('Archive', 'b')];
    const rows = pinnedRows(
      [
        { accountId: SHARED_ACCOUNT, name: 'Archive' },
        { accountId: 'a', name: 'Gone' },
        { accountId: 'a', name: 'Projects/ACME' },
      ],
      folders,
    );
    expect(rows.map((row) => [row.label, row.shared, row.depth, row.hasChildren])).toEqual([
      ['Archive', true, 0, false],
      ['Projects / ACME', false, 0, false],
    ]);
    expect(rows[0]?.folder?.unread).toBe(2);
    expect(new Set(rows.map((row) => row.key)).size).toBe(2);
  });

  it('shows the subfolders of a pinned folder below it, foldable on their own', () => {
    const folders = [
      folder('Projects'),
      folder('Projects/ACME'),
      folder('Projects/ACME/2026'),
      folder('Projects/Beta'),
      folder('ProjectsOld'),
      folder('Projects/Gamma', 'b'),
    ];
    const pins = [
      { accountId: 'a', name: 'Projects/ACME' },
      { accountId: 'a', name: 'Projects' },
    ];
    const rows = pinnedRows(pins, folders);
    expect(rows.map((row) => [row.label, row.depth, row.hasChildren, row.folder?.name])).toEqual([
      ['Projects / ACME', 0, true, 'Projects/ACME'],
      ['2026', 1, false, 'Projects/ACME/2026'],
      ['Projects', 0, true, 'Projects'],
      ['ACME', 1, true, 'Projects/ACME'],
      ['2026', 2, false, 'Projects/ACME/2026'],
      ['Beta', 1, false, 'Projects/Beta'],
    ]);
    expect(new Set(rows.map((row) => row.key)).size).toBe(rows.length);
    expect(rows.every((row) => row.accountId === 'a')).toBe(true);
    const acmeUnderProjects = rows[3]?.key ?? '';
    const folded = pinnedRows(pins, folders, new Set([acmeUnderProjects]));
    expect(folded.map((row) => row.label)).toEqual([
      'Projects / ACME',
      '2026',
      'Projects',
      'ACME',
      'Beta',
    ]);
  });
});
