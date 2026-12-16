import { decodeKey } from './web-push.service';

describe('decodeKey', () => {
  it('decodes base64url without padding', () => {
    expect(Array.from(decodeKey('-_8'))).toEqual([0xfb, 0xff]);
  });

  it('decodes a 65-byte VAPID point', () => {
    const point = new Uint8Array(65).fill(4);
    const key = btoa(String.fromCharCode(...point))
      .replace(/\+/g, '-')
      .replace(/\//g, '_')
      .replace(/=+$/, '');
    expect(decodeKey(key)).toEqual(point);
  });
});
