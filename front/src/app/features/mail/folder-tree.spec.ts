import type { MailFolder } from '@domain/contracts';
import {
  commonFolders,
  folderLabel,
  folderRows,
  folderSections,
  isWithin,
  moveTargets,
  sharedFolders,
} from './folder-tree';

/**
 * Build a folder.
 *
 * @param name - Server name ("/" separated).
 * @param accountId - Account.
 * @returns Folder.
 */
function folder(name: string, accountId = 'a'): MailFolder {
  return { account_id: accountId, name, path: name.split('/'), unread: 0, total: 0 };
}

describe('folderRows', () => {
  it('nests subfolders under their category, implied categories included', () => {
    const rows = folderRows(
      [folder('Projects'), folder('Projects/ACME'), folder('[Gmail]/Trash'), folder('Archive')],
      new Set(),
    );
    expect(rows.map((row) => [row.label, row.depth, row.folder?.name ?? null])).toEqual([
      ['Projects', 0, 'Projects'],
      ['ACME', 1, 'Projects/ACME'],
      ['[Gmail]', 0, null],
      ['Trash', 1, '[Gmail]/Trash'],
      ['Archive', 0, 'Archive'],
    ]);
    expect(rows[0]?.hasChildren).toBe(true);
    expect(rows[4]?.hasChildren).toBe(false);
  });

  it('folds collapsed categories and keeps accounts apart', () => {
    const open = folderRows([folder('Projects/ACME'), folder('Projects', 'b')], new Set());
    const projectsKey = open[0]?.key ?? '';
    const folded = folderRows(
      [folder('Projects/ACME'), folder('Projects', 'b')],
      new Set([projectsKey]),
    );
    expect(folded.map((row) => [row.accountId, row.label])).toEqual([
      ['a', 'Projects'],
      ['b', 'Projects'],
    ]);
  });

  it('labels a folder with its full path', () => {
    expect(folderLabel(folder('Projects/ACME'))).toBe('Projects / ACME');
  });
});

describe('moveTargets', () => {
  it('offers the inbox and the folders every account has', () => {
    const folders = [folder('Archive'), folder('Archive', 'b'), folder('Only/A')];
    expect(moveTargets(folders, ['a', 'b']).map((target) => target.label)).toEqual([
      'Inbox',
      'Archive',
    ]);
    expect(moveTargets(folders, ['a']).map((target) => target.name)).toEqual([
      'INBOX',
      'Archive',
      'Only/A',
    ]);
    expect(moveTargets(folders, [])).toEqual([]);
  });
});

describe('isWithin', () => {
  it('matches the folder itself and its subfolders of the same account', () => {
    expect(isWithin(folder('News'), folder('News'))).toBe(true);
    expect(isWithin(folder('News/Daily'), folder('News'))).toBe(true);
    expect(isWithin(folder('Newsletter'), folder('News'))).toBe(false);
    expect(isWithin(folder('News/Daily', 'b'), folder('News'))).toBe(false);
  });
});

describe('shared folders', () => {
  it('merges names found in several accounts and sums their counts', () => {
    const folders = [
      { ...folder('Archive'), unread: 1, total: 4 },
      { ...folder('Archive', 'b'), unread: 2, total: 5 },
      folder('Only/A'),
    ];
    expect(sharedFolders(folders)).toEqual([
      { name: 'Archive', path: ['Archive'], unread: 3, total: 9, accountIds: ['a', 'b'] },
    ]);
  });

  it('groups folders per account in the given order', () => {
    const sections = folderSections([folder('X', 'b'), folder('Y', 'a')], ['a', 'b', 'c']);
    expect(sections.map((section) => section.accountId)).toEqual(['a', 'b']);
  });

  it('offers as parents only folders every picked account has', () => {
    const folders = [folder('Archive'), folder('Archive', 'b'), folder('Only/A')];
    expect(commonFolders(folders, ['a', 'b']).map((target) => target.name)).toEqual(['Archive']);
    expect(commonFolders(folders, ['a']).map((target) => target.name)).toEqual([
      'Archive',
      'Only/A',
    ]);
  });
});
