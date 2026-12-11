import { backendUrl } from '../api/api-client';

/**
 * Look and layout preferences of this device (theme, appearance, panel widths, view modes) and the
 * search history shared by every device.
 *
 * The server keeps them (a browser killed at shutdown loses its last localStorage writes);
 * localStorage is only a cache read synchronously, so pages render before the server answers.
 */

/** Preference key → value, as localStorage holds them; null removes the key. */
export type PrefChanges = Record<string, string | null>;

/** Server answer of `/device/prefs`. */
interface DevicePrefsAnswer {
  readonly device_id: string;
  readonly prefs: Readonly<Record<string, string>>;
}

const PREFS_URL = backendUrl('/device/prefs');
/** Copy of the device id, sent when the HttpOnly cookie got lost. */
const DEVICE_ID_KEY = 'ac.device.id';
const DEVICE_HEADER = 'X-Device-Id';
/** Keys the server stores (the backend accepts the same prefixes). */
const SYNCED_KEY = /^(athena|ac|meetings)\.[A-Za-z0-9._-]{1,96}$/;
/** Keys that stay in this browser: the device id, counters and loading placeholders. */
const LOCAL_ONLY_KEYS: ReadonlySet<string> = new Set([
  DEVICE_ID_KEY,
  'ac.telemetry.counters',
  'ac.activity.source-count',
]);
/** Delay grouping quick changes (dragged widths) into one request. */
const SEND_DELAY_MS = 400;
/** Longest wait for the server at startup before rendering with the cached values. */
export const LOAD_TIMEOUT_MS = 2500;

let pending: PrefChanges = {};
let sendTimer: ReturnType<typeof setTimeout> | null = null;
let listening = false;

/**
 * Whether the server stores a key.
 *
 * @param key - Storage key.
 * @returns True for synced keys.
 */
export function isSyncedKey(key: string): boolean {
  return SYNCED_KEY.test(key) && !LOCAL_ONLY_KEYS.has(key);
}

/**
 * Read a preference from the local cache.
 *
 * @param key - Storage key.
 * @returns Value, null when missing or storage is blocked.
 */
export function readPref(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

/**
 * Save a preference locally and send it to the server (grouped, see SEND_DELAY_MS).
 *
 * @param key - Storage key.
 * @param value - Value.
 */
export function writePref(key: string, value: string): void {
  if (readPref(key) === value) {
    return;
  }
  try {
    localStorage.setItem(key, value);
  } catch {
    // Storage blocked (private mode): the server copy still keeps it.
  }
  if (isSyncedKey(key)) {
    queueChange(key, value);
  }
}

/**
 * Queue a change for the next request.
 *
 * @param key - Storage key.
 * @param value - Value.
 */
function queueChange(key: string, value: string): void {
  pending = { ...pending, [key]: value };
  if (sendTimer !== null) {
    clearTimeout(sendTimer);
  }
  sendTimer = setTimeout(() => void flushPrefs(), SEND_DELAY_MS);
}

/**
 * Send the queued changes now (keepalive: survives the page closing).
 *
 * @returns Resolves once the server answered (or failed: offline, signed out).
 */
export async function flushPrefs(): Promise<void> {
  if (sendTimer !== null) {
    clearTimeout(sendTimer);
    sendTimer = null;
  }
  const changes = pending;
  pending = {};
  if (Object.keys(changes).length === 0) {
    return;
  }
  try {
    await request('PATCH', changes);
  } catch {
    // Offline or signed out: the next load uploads the values only this browser has.
  }
}

/**
 * Flush when the page is hidden (queued changes would be lost on close), reload when it shows
 * again (search history another device added).
 */
function listenForVisibility(): void {
  if (listening || typeof document === 'undefined') {
    return;
  }
  listening = true;
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'hidden') {
      void flushPrefs();
    } else {
      void loadDevicePrefs().catch(() => undefined);
    }
  });
}

/**
 * Call `/device/prefs`, sending the device id copy.
 *
 * @param method - GET reads, PATCH changes.
 * @param changes - Changes (PATCH only).
 * @returns Device id and preferences.
 */
async function request(method: 'GET' | 'PATCH', changes?: PrefChanges): Promise<DevicePrefsAnswer> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json' };
  const deviceId = readPref(DEVICE_ID_KEY);
  if (deviceId !== null) {
    headers[DEVICE_HEADER] = deviceId;
  }
  const response = await fetch(PREFS_URL, {
    method,
    headers,
    credentials: 'same-origin',
    keepalive: method === 'PATCH',
    body: changes === undefined ? undefined : JSON.stringify({ changes }),
  });
  if (!response.ok) {
    throw new Error(`Device preferences: HTTP ${String(response.status)}`);
  }
  return (await response.json()) as DevicePrefsAnswer;
}

/**
 * Synced keys of the local cache.
 *
 * @returns Key → value.
 */
function localSyncedPrefs(): Record<string, string> {
  const found: Record<string, string> = {};
  try {
    for (let index = 0; index < localStorage.length; index++) {
      const key = localStorage.key(index);
      const value = key === null ? null : localStorage.getItem(key);
      if (key !== null && value !== null && isSyncedKey(key)) {
        found[key] = value;
      }
    }
  } catch {
    // Storage blocked: nothing cached.
  }
  return found;
}

/**
 * Copy the server values into the local cache (the server wins).
 *
 * @param answer - Server answer.
 */
function cacheAnswer(answer: DevicePrefsAnswer): void {
  try {
    localStorage.setItem(DEVICE_ID_KEY, answer.device_id);
    for (const [key, value] of Object.entries(answer.prefs)) {
      if (isSyncedKey(key) && !(key in pending)) {
        localStorage.setItem(key, value);
      }
    }
  } catch {
    // Storage blocked: pages read the defaults.
  }
}

/**
 * Values this browser has but the server lacks (set before this feature, or while offline).
 *
 * @param server - Server preferences.
 * @returns Changes to upload.
 */
export function missingOnServer(server: Readonly<Record<string, string>>): PrefChanges {
  return Object.fromEntries(Object.entries(localSyncedPrefs()).filter(([key]) => !(key in server)));
}

/**
 * Load the server preferences into the local cache, uploading the values only this browser has.
 *
 * @returns Resolves once cached (rejects when the server cannot be reached or refuses).
 */
export async function loadDevicePrefs(): Promise<void> {
  const answer = await request('GET');
  cacheAnswer(answer);
  const upload = missingOnServer(answer.prefs);
  if (Object.keys(upload).length > 0) {
    cacheAnswer(await request('PATCH', upload));
  }
}

/**
 * Start-up: load the server preferences (giving up after a delay: pages then use the cached
 * values) and follow page visibility.
 *
 * @param timeoutMs - Longest wait.
 * @returns Resolves in every case.
 */
export async function startDevicePrefs(timeoutMs: number = LOAD_TIMEOUT_MS): Promise<void> {
  listenForVisibility();
  let timer: ReturnType<typeof setTimeout> | undefined;
  const timeout = new Promise<void>((resolve) => {
    timer = setTimeout(resolve, timeoutMs);
  });
  await Promise.race([loadDevicePrefs().catch(() => undefined), timeout]);
  clearTimeout(timer);
}
