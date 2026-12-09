import type { RemoteAccessStatus } from '@domain/contracts';
import { isSettling, isSignedIn, stateTag } from './remote-access-view';

const BASE: RemoteAccessStatus = {
  available: true,
  enabled: false,
  state: 'NeedsLogin',
  hostname: 'athenacognis',
  url: '',
  login_url: '',
  tailnet: '',
  https: false,
  reason: '',
  addresses: [],
};

describe('remote access view', () => {
  it('shows a fresh install as disabled and idle', () => {
    expect(stateTag(BASE).label).toBe('Disabled');
    expect(isSettling(BASE)).toBe(false);
    expect(isSignedIn(BASE)).toBe(false);
  });

  it('waits for sign-in while a login is pending', () => {
    const pending = { ...BASE, enabled: true, login_url: 'https://login.tailscale.com/a/x' };
    expect(stateTag(pending)).toEqual({ label: 'Waiting for sign-in', severity: 'warn' });
    expect(isSettling(pending)).toBe(true);
  });

  it('stops polling once connected with an address', () => {
    const running = { ...BASE, enabled: true, state: 'Running', url: 'https://a.b.ts.net' };
    expect(stateTag(running).label).toBe('Connected');
    expect(isSettling(running)).toBe(false);
    expect(isSignedIn(running)).toBe(true);
  });

  it('flags a missing container', () => {
    expect(stateTag({ ...BASE, available: false }).severity).toBe('danger');
    expect(stateTag(null).label).toBe('Loading');
  });
});
