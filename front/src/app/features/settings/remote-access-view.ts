import type { RemoteAccessStatus } from '@domain/contracts';

/** Tag severities used by the section. */
export type TagSeverity = 'success' | 'info' | 'warn' | 'secondary' | 'danger';

/** Tag shown next to the section title. */
export interface StateTag {
  readonly label: string;
  readonly severity: TagSeverity;
}

const RUNNING = 'Running';
const NEEDS_LOGIN = 'NeedsLogin';
const NEEDS_MACHINE_AUTH = 'NeedsMachineAuth';

/**
 * Tag describing the remote access state.
 *
 * @param status - Backend state, null before it arrives.
 * @returns Label and severity.
 */
export function stateTag(status: RemoteAccessStatus | null): StateTag {
  if (status === null) {
    return { label: 'Loading', severity: 'secondary' };
  }
  if (!status.available) {
    return { label: 'Unavailable', severity: 'danger' };
  }
  if (!status.enabled) {
    return { label: 'Disabled', severity: 'secondary' };
  }
  if (status.state === RUNNING) {
    return { label: 'Connected', severity: 'success' };
  }
  if (status.state === NEEDS_LOGIN || status.state === NEEDS_MACHINE_AUTH) {
    return { label: 'Waiting for sign-in', severity: 'warn' };
  }
  return { label: 'Connecting', severity: 'info' };
}

/**
 * Whether the state is expected to change on its own soon (login, connection).
 *
 * @param status - Backend state, null before it arrives.
 * @returns True while enabled but not yet connected with an address.
 */
export function isSettling(status: RemoteAccessStatus | null): boolean {
  if (status === null || !status.available || !status.enabled) {
    return false;
  }
  return status.state !== RUNNING || status.url === '';
}

/**
 * Whether a device was ever signed in (enabled or stopped with a key).
 *
 * @param status - Backend state, null before it arrives.
 * @returns True when "Sign out" makes sense.
 */
export function isSignedIn(status: RemoteAccessStatus | null): boolean {
  if (!status?.available) {
    return false;
  }
  return status.state !== NEEDS_LOGIN && status.state !== '' && status.state !== 'NoState';
}
