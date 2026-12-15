import type { MailFolder } from '@domain/contracts';
import { readPref, writePref } from '../../core/device/device-prefs';
import {
  asTreeFolder,
  type FolderRow,
  folderLabel,
  folderRows,
  isWithin,
  SHARED_ACCOUNT,
  sharedFolders,
} from './folder-tree';

/** Folder kept on top of the sidebar: one account's folder, or a merged one (SHARED_ACCOUNT). */
export interface PinnedFolder {
  readonly accountId: string;
  /** Server name. */
  readonly name: string;
}

/** Pinned row of the sidebar. */
export interface PinnedRow extends FolderRow {
  /** Merged folder of every account having it. */
  readonly shared: boolean;
}

/** Device preference key of the pinned folders (JSON list, in pin order). */
const PINNED_KEY = 'ac.mail.pinnedFolders';
/** Row key prefix: pinned rows never share a key (drop highlight) with tree rows. */
const PIN_KEY_PREFIX = 'pin';
const KEY_SEPARATOR = '\u0000';
/** Hierarchy delimiters IMAP servers use between folder levels. */
const DELIMITERS: ReadonlySet<string> = new Set(['/', '.']);

/**
 * Whether a stored value is a pinned folder.
 *
 * @param value - Parsed JSON item.
 * @returns True for `{ accountId, name }` strings.
 */
function isPin(value: unknown): value is PinnedFolder {
  if (typeof value !== 'object' || value === null) {
    return false;
  }
  const pin = value as Record<string, unknown>;
  return typeof pin['accountId'] === 'string' && typeof pin['name'] === 'string';
}

/**
 * Pinned folders from their stored JSON.
 *
 * @param raw - Stored value.
 * @returns Pins, empty when missing or invalid.
 */
export function parsePins(raw: string | null): PinnedFolder[] {
  if (raw === null) {
    return [];
  }
  try {
    const parsed: unknown = JSON.parse(raw);
    return Array.isArray(parsed)
      ? parsed.filter(isPin).map((pin) => ({ accountId: pin.accountId, name: pin.name }))
      : [];
  } catch {
    return [];
  }
}

/**
 * Pinned folders of this device.
 *
 * @returns Pins in pin order.
 */
export function readPins(): PinnedFolder[] {
  return parsePins(readPref(PINNED_KEY));
}

/**
 * Remember the pinned folders.
 *
 * @param pins - Pins in pin order.
 */
export function savePins(pins: readonly PinnedFolder[]): void {
  writePref(PINNED_KEY, JSON.stringify(pins));
}

/**
 * Whether a folder is pinned.
 *
 * @param pins - Pins.
 * @param folder - Folder (account SHARED_ACCOUNT for a merged one).
 * @returns True when pinned.
 */
export function isPinned(
  pins: readonly PinnedFolder[],
  folder: Pick<MailFolder, 'account_id' | 'name'>,
): boolean {
  return pins.some((pin) => pin.accountId === folder.account_id && pin.name === folder.name);
}

/**
 * Pin a folder at the end, or unpin it.
 *
 * @param pins - Pins.
 * @param folder - Folder.
 * @returns New pins.
 */
export function togglePin(
  pins: readonly PinnedFolder[],
  folder: Pick<MailFolder, 'account_id' | 'name'>,
): PinnedFolder[] {
  if (isPinned(pins, folder)) {
    return pins.filter((pin) => pin.accountId !== folder.account_id || pin.name !== folder.name);
  }
  return [...pins, { accountId: folder.account_id, name: folder.name }];
}

/**
 * Whether a server name is a folder or one of its subfolders.
 *
 * @param name - Name checked.
 * @param parent - Possible parent name.
 * @returns True when equal or nested inside.
 */
function isNameWithin(name: string, parent: string): boolean {
  return name === parent || (name.startsWith(parent) && DELIMITERS.has(name.charAt(parent.length)));
}

/**
 * Follow a renamed folder: its pin and its subfolders' pins take the new name.
 *
 * @param pins - Pins.
 * @param accountId - Account of the folder.
 * @param oldName - Server name before.
 * @param newName - Server name after.
 * @returns New pins.
 */
export function renamePins(
  pins: readonly PinnedFolder[],
  accountId: string,
  oldName: string,
  newName: string,
): PinnedFolder[] {
  return pins.map((pin) =>
    pin.accountId === accountId && isNameWithin(pin.name, oldName)
      ? { accountId, name: newName + pin.name.slice(oldName.length) }
      : pin,
  );
}

/**
 * Drop the pins of a deleted folder and its subfolders.
 *
 * @param pins - Pins.
 * @param accountId - Account of the folder.
 * @param name - Server name.
 * @returns New pins.
 */
export function removePins(
  pins: readonly PinnedFolder[],
  accountId: string,
  name: string,
): PinnedFolder[] {
  return pins.filter((pin) => pin.accountId !== accountId || !isNameWithin(pin.name, name));
}

/**
 * Folder a pin points to among the shown folders.
 *
 * @param pin - Pin.
 * @param candidates - Folders of the shown accounts, or merged ones for a merged pin.
 * @returns Folder, undefined when not shown (other account filtered, deleted, not loaded).
 */
function pinnedFolder(
  pin: PinnedFolder,
  candidates: readonly MailFolder[],
): MailFolder | undefined {
  return candidates.find(
    (folder) => folder.account_id === pin.accountId && folder.name === pin.name,
  );
}

/**
 * A folder with its path made relative to a pinned ancestor, in that pin's own key scope.
 *
 * @param folder - Folder inside the pinned one.
 * @param root - Pinned folder.
 * @param scope - Key scope of the pin (stands in for the account in row keys).
 * @returns Tree folder rooted at the pinned folder.
 */
function scopedFolder(folder: MailFolder, root: MailFolder, scope: string): MailFolder {
  const rootDepth = Math.max(root.path.length - 1, 0);
  const path = folder.path.length > 0 ? folder.path.slice(rootDepth) : [folder.name];
  return { ...folder, account_id: scope, path };
}

/**
 * Folders shown under a pin: the pinned folder and its subfolders.
 *
 * @param root - Pinned folder.
 * @param candidates - Folders of its account (or merged ones).
 * @returns Folders in server order.
 */
function pinnedSubtree(root: MailFolder, candidates: readonly MailFolder[]): MailFolder[] {
  if (root.path.length === 0) {
    return [root];
  }
  return candidates.filter((folder) => isWithin(folder, root));
}

/**
 * Rows of one pin: the pinned folder (full path label) with its subfolders below.
 *
 * @param root - Pinned folder.
 * @param candidates - Folders of its account (or merged ones).
 * @param collapsed - Keys of the folded rows.
 * @returns Rows in display order.
 */
function pinRows(
  root: MailFolder,
  candidates: readonly MailFolder[],
  collapsed: ReadonlySet<string>,
): PinnedRow[] {
  const scope = [PIN_KEY_PREFIX, root.account_id, root.name].join(KEY_SEPARATOR);
  const originals = new Map<MailFolder, MailFolder>();
  const scoped = pinnedSubtree(root, candidates).map((folder) => {
    const tree = scopedFolder(folder, root, scope);
    originals.set(tree, folder);
    return tree;
  });
  return folderRows(scoped, collapsed).map((row) => ({
    ...row,
    accountId: root.account_id,
    label: row.depth === 0 ? folderLabel(root) : row.label,
    folder: row.folder === null ? null : (originals.get(row.folder) ?? null),
    shared: root.account_id === SHARED_ACCOUNT,
  }));
}

/**
 * Rows of the Pinned panel, in pin order, for the folders currently shown.
 *
 * Each pinned folder comes with its subfolders, foldable like in the Folders panel.
 *
 * @param pins - Pins.
 * @param folders - Folders of the shown accounts.
 * @param collapsed - Keys of the folded rows.
 * @returns Rows; pinned folders labelled with their full path.
 */
export function pinnedRows(
  pins: readonly PinnedFolder[],
  folders: readonly MailFolder[],
  collapsed: ReadonlySet<string> = new Set(),
): PinnedRow[] {
  const merged = sharedFolders(folders).map(asTreeFolder);
  return pins.flatMap((pin) => {
    const candidates = pin.accountId === SHARED_ACCOUNT ? merged : folders;
    const root = pinnedFolder(pin, candidates);
    return root === undefined ? [] : pinRows(root, candidates, collapsed);
  });
}
