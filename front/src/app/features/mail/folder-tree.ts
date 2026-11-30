import type { MailFolder } from '@domain/contracts';

/** One line of the Folders panel: a folder, or a category the server only implies. */
export interface FolderRow {
  /** Unique per account and path (also the collapse key). */
  readonly key: string;
  readonly accountId: string;
  /** Last level of the path. */
  readonly label: string;
  /** Nesting level, 0 = top. */
  readonly depth: number;
  /** Folder to open, null for a category with no folder of its own. */
  readonly folder: MailFolder | null;
  readonly hasChildren: boolean;
}

/** Node of the folder tree while it is built. */
interface FolderNode {
  readonly key: string;
  readonly accountId: string;
  readonly label: string;
  readonly depth: number;
  folder: MailFolder | null;
  readonly children: FolderNode[];
}

const KEY_SEPARATOR = '\u0000';

/**
 * Build the folder tree of every account, in server order.
 *
 * @param folders - Folders with their path.
 * @returns Top-level nodes.
 */
function buildTree(folders: readonly MailFolder[]): FolderNode[] {
  const roots: FolderNode[] = [];
  const nodes = new Map<string, FolderNode>();
  for (const folder of folders) {
    const path = folder.path.length > 0 ? folder.path : [folder.name];
    let siblings = roots;
    let node: FolderNode | undefined;
    path.forEach((label, depth) => {
      const key = [folder.account_id, ...path.slice(0, depth + 1)].join(KEY_SEPARATOR);
      node = nodes.get(key);
      if (node === undefined) {
        node = { key, accountId: folder.account_id, label, depth, folder: null, children: [] };
        nodes.set(key, node);
        siblings.push(node);
      }
      siblings = node.children;
    });
    if (node !== undefined) {
      node.folder = folder;
    }
  }
  return roots;
}

/**
 * Lines of the Folders panel: categories with their subfolders below, collapsed ones folded.
 *
 * @param folders - Folders with their path (`Category/Subcategory`).
 * @param collapsed - Keys of the folded categories.
 * @returns Rows in display order.
 */
export function folderRows(
  folders: readonly MailFolder[],
  collapsed: ReadonlySet<string>,
): FolderRow[] {
  const rows: FolderRow[] = [];
  const visit = (node: FolderNode): void => {
    rows.push({
      key: node.key,
      accountId: node.accountId,
      label: node.label,
      depth: node.depth,
      folder: node.folder,
      hasChildren: node.children.length > 0,
    });
    if (!collapsed.has(node.key)) {
      node.children.forEach(visit);
    }
  };
  buildTree(folders).forEach(visit);
  return rows;
}

/**
 * Readable full path of a folder (menus, titles).
 *
 * @param folder - Folder.
 * @returns e.g. "Projects / ACME".
 */
export function folderLabel(folder: Pick<MailFolder, 'name' | 'path'>): string {
  return folder.path.length > 0 ? folder.path.join(' / ') : folder.name;
}

/** Server name of the inbox, a move target besides the folders. */
export const INBOX_FOLDER = 'INBOX';

/** Folder offered by the Move menu. */
export interface MoveTarget {
  readonly name: string;
  readonly label: string;
}

/**
 * Folders mail of these accounts can move to: the inbox, then the folders every account has.
 *
 * @param folders - Folders of all shown accounts.
 * @param accountIds - Accounts of the mail to move.
 * @returns Targets, empty without accounts.
 */
export function moveTargets(
  folders: readonly MailFolder[],
  accountIds: readonly string[],
): MoveTarget[] {
  const accounts = new Set(accountIds);
  if (accounts.size === 0) {
    return [];
  }
  const owners = new Map<string, { folder: MailFolder; accounts: Set<string> }>();
  for (const folder of folders) {
    if (!accounts.has(folder.account_id)) {
      continue;
    }
    const entry = owners.get(folder.name) ?? { folder, accounts: new Set<string>() };
    entry.accounts.add(folder.account_id);
    owners.set(folder.name, entry);
  }
  const common = [...owners.values()]
    .filter((entry) => entry.accounts.size === accounts.size)
    .map((entry) => ({ name: entry.folder.name, label: folderLabel(entry.folder) }));
  return [{ name: INBOX_FOLDER, label: 'Inbox' }, ...common];
}

/**
 * Whether a folder is another one or one of its subfolders (same account).
 *
 * @param folder - Folder checked.
 * @param parent - Possible parent.
 * @returns True when equal or nested inside.
 */
export function isWithin(
  folder: Pick<MailFolder, 'account_id' | 'path'>,
  parent: Pick<MailFolder, 'account_id' | 'path'>,
): boolean {
  return (
    folder.account_id === parent.account_id &&
    folder.path.length >= parent.path.length &&
    parent.path.every((level, index) => folder.path[index] === level)
  );
}

/** Folder name present in several accounts, shown merged on top of the Folders panel. */
export interface SharedFolder {
  readonly name: string;
  readonly path: readonly string[];
  /** Totals over every account having it. */
  readonly unread: number;
  readonly total: number;
  readonly accountIds: readonly string[];
}

/** Pseudo account of the merged folder rows (tree keys, colors). */
export const SHARED_ACCOUNT = '*';

/**
 * Folder names several accounts have, with summed counts, in first-seen order.
 *
 * @param folders - Folders of the shown accounts.
 * @returns Merged folders (names found in one account only are left out).
 */
export function sharedFolders(folders: readonly MailFolder[]): SharedFolder[] {
  const byName = new Map<string, SharedFolder>();
  for (const folder of folders) {
    const known = byName.get(folder.name);
    byName.set(folder.name, {
      name: folder.name,
      path: folder.path,
      unread: (known?.unread ?? 0) + folder.unread,
      total: (known?.total ?? 0) + folder.total,
      accountIds: [...(known?.accountIds ?? []), folder.account_id],
    });
  }
  return [...byName.values()].filter((folder) => new Set(folder.accountIds).size > 1);
}

/**
 * A merged folder as a tree folder (for folderRows).
 *
 * @param folder - Merged folder.
 * @returns Folder of the pseudo account.
 */
export function asTreeFolder(folder: SharedFolder): MailFolder {
  return {
    account_id: SHARED_ACCOUNT,
    name: folder.name,
    path: folder.path,
    unread: folder.unread,
    total: folder.total,
  };
}

/**
 * Folders grouped per account, accounts in the given order.
 *
 * @param folders - Folders.
 * @param accountIds - Account order.
 * @returns Non-empty groups.
 */
export function folderSections(
  folders: readonly MailFolder[],
  accountIds: readonly string[],
): { readonly accountId: string; readonly folders: MailFolder[] }[] {
  return accountIds
    .map((accountId) => ({
      accountId,
      folders: folders.filter((folder) => folder.account_id === accountId),
    }))
    .filter((section) => section.folders.length > 0);
}

/**
 * Folders every given account has (inbox aside): parents offered when creating in several.
 *
 * @param folders - Folders of the shown accounts.
 * @param accountIds - Accounts picked.
 * @returns Common folders with their labels.
 */
export function commonFolders(
  folders: readonly MailFolder[],
  accountIds: readonly string[],
): MoveTarget[] {
  return moveTargets(folders, accountIds).filter((target) => target.name !== INBOX_FOLDER);
}
