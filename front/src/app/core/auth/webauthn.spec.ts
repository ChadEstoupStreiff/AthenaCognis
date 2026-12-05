import type { CreationOptionsJson } from '@domain/contracts';
import { fromBase64Url, passkeysSupported, toBase64Url, toCreationOptions } from './webauthn';

describe('base64url', () => {
  it('round-trips bytes without padding or url-unsafe characters', () => {
    const bytes = new Uint8Array([251, 255, 0, 62, 63]).buffer;
    const text = toBase64Url(bytes);
    expect(text).toBe('-_8APj8');
    expect(new Uint8Array(fromBase64Url(text))).toEqual(new Uint8Array(bytes));
  });
});

describe('toCreationOptions', () => {
  it('decodes binary fields', () => {
    const json: CreationOptionsJson = {
      rp: { id: 'athena.example', name: 'AthenaCognis' },
      user: { id: 'AQI', name: 'owner', displayName: 'owner' },
      challenge: 'AwQ',
      pubKeyCredParams: [{ type: 'public-key', alg: -7 }],
      excludeCredentials: [{ id: 'BQY', type: 'public-key' }],
    };
    const options = toCreationOptions(json);
    expect(new Uint8Array(options.user.id as ArrayBuffer)).toEqual(new Uint8Array([1, 2]));
    expect(new Uint8Array(options.challenge as ArrayBuffer)).toEqual(new Uint8Array([3, 4]));
    expect(new Uint8Array(options.excludeCredentials?.[0]?.id as ArrayBuffer)).toEqual(
      new Uint8Array([5, 6]),
    );
  });
});

describe('passkeysSupported', () => {
  it('needs a secure context with WebAuthn', () => {
    expect(passkeysSupported(null)).toBe(false);
    expect(
      passkeysSupported({ isSecureContext: false, PublicKeyCredential: {} } as unknown as Window),
    ).toBe(false);
    expect(
      passkeysSupported({ isSecureContext: true, PublicKeyCredential: {} } as unknown as Window),
    ).toBe(true);
  });
});
