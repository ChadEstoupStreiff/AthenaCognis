import {
  flushPrefs,
  isSyncedKey,
  loadDevicePrefs,
  missingOnServer,
  readPref,
  writePref,
} from './device-prefs';

/**
 * Fake `fetch` answering `/device/prefs` like the backend.
 *
 * @param server - Server preferences, updated by PATCH calls.
 * @returns Mock recording the calls.
 */
function fakeServer(server: Record<string, string>): ReturnType<typeof vi.fn> {
  const mock = vi.fn((_url: string, init: RequestInit) => {
    if (init.method === 'PATCH') {
      const { changes } = JSON.parse(init.body as string) as { changes: Record<string, string> };
      Object.assign(server, changes);
    }
    const answer = { device_id: '00000000-0000-0000-0000-000000000001', prefs: { ...server } };
    return Promise.resolve(new Response(JSON.stringify(answer), { status: 200 }));
  });
  vi.stubGlobal('fetch', mock);
  return mock;
}

describe('device preferences', () => {
  beforeEach(() => {
    localStorage.clear();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('keeps counters and the device id out of the server copy', () => {
    expect(isSyncedKey('athena.theme')).toBe(true);
    expect(isSyncedKey('ac.mail.sideWidth.v2')).toBe(true);
    expect(isSyncedKey('ac.telemetry.counters')).toBe(false);
    expect(isSyncedKey('ac.device.id')).toBe(false);
    expect(isSyncedKey('other')).toBe(false);
  });

  it('restores a theme the browser lost (killed before writing its storage)', async () => {
    fakeServer({ 'athena.theme': 'light' });
    await loadDevicePrefs();
    expect(readPref('athena.theme')).toBe('light');
    expect(readPref('ac.device.id')).toBe('00000000-0000-0000-0000-000000000001');
  });

  it('uploads values only this browser has, the server winning the others', async () => {
    localStorage.setItem('athena.theme', 'system');
    localStorage.setItem('ac.notes.syncScroll', '1');
    const server = { 'athena.theme': 'light' };
    expect(missingOnServer(server)).toEqual({ 'ac.notes.syncScroll': '1' });
    fakeServer(server);
    await loadDevicePrefs();
    expect(readPref('athena.theme')).toBe('light');
    expect(server).toEqual({ 'athena.theme': 'light', 'ac.notes.syncScroll': '1' });
  });

  it('sends changed values, once, with the device id copy', async () => {
    localStorage.setItem('ac.device.id', 'abc');
    const fetchMock = fakeServer({});
    writePref('athena.theme', 'dark');
    writePref('athena.theme', 'dark');
    writePref('ac.telemetry.counters', '{}');
    await flushPrefs();
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const init = fetchMock.mock.calls[0]?.[1] as RequestInit;
    expect(JSON.parse(init.body as string)).toEqual({ changes: { 'athena.theme': 'dark' } });
    expect((init.headers as Record<string, string>)['X-Device-Id']).toBe('abc');
  });
});
