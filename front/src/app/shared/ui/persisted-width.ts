import { effect, signal, type WritableSignal } from '@angular/core';
import { readPref, writePref } from '../../core/device/device-prefs';

/**
 * Stored panel width, or the fallback when missing or unreadable.
 *
 * @param key - Storage key.
 * @param fallback - Default width.
 * @returns Width in pixels.
 */
function readWidth(key: string, fallback: number): number {
  const stored = Number(readPref(key));
  return Number.isFinite(stored) && stored > 0 ? stored : fallback;
}

/**
 * Panel width signal remembered per device (call in an injection context).
 *
 * @param key - Storage key.
 * @param fallback - Default width.
 * @returns Writable width signal saved on every change.
 */
export function persistedWidth(key: string, fallback: number): WritableSignal<number> {
  const width = signal(readWidth(key, fallback));
  effect(() => {
    writePref(key, String(width()));
  });
  return width;
}
