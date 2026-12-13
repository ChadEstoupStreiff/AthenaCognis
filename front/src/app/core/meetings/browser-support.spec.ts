import { browserName, deviceAudioUnsupported, tabAudioUnsupported } from './browser-support';

const FIREFOX =
  'Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:161.0) Gecko/20100101 Firefox/161.0';
const SAFARI =
  'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/19.0 Safari/605.1.15';
const CHROME =
  'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36';
const IPHONE =
  'Mozilla/5.0 (iPhone; CPU iPhone OS 19_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/19.0 Mobile/15E148 Safari/604.1';

/**
 * Install fake media devices.
 *
 * @param tabAudio - Whether the browser knows suppressLocalAudioPlayback (Chromium).
 */
function fakeDevices(tabAudio: boolean): void {
  Object.defineProperty(navigator, 'mediaDevices', {
    configurable: true,
    value: {
      getDisplayMedia: (): void => undefined,
      enumerateDevices: (): void => undefined,
      getSupportedConstraints: () => (tabAudio ? { suppressLocalAudioPlayback: true } : {}),
    },
  });
}

describe('browser support', () => {
  it('names Firefox and Safari, not Chrome', () => {
    expect(browserName(FIREFOX)).toBe('Firefox');
    expect(browserName(SAFARI)).toBe('Safari');
    expect(browserName(CHROME)).toBe('this browser');
  });

  it('refuses tab audio on Firefox with the browser name', () => {
    fakeDevices(false);
    expect(tabAudioUnsupported(FIREFOX)).toBe("Doesn't work on Firefox");
  });

  it('allows tab audio on Chrome', () => {
    fakeDevices(true);
    expect(tabAudioUnsupported(CHROME)).toBeNull();
  });

  it('allows computer audio through a device on Firefox, not on phones', () => {
    fakeDevices(false);
    expect(deviceAudioUnsupported(FIREFOX)).toBeNull();
    expect(deviceAudioUnsupported(IPHONE)).toBe("Doesn't work on phones and tablets");
  });
});
