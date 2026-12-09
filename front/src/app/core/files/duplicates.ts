import { inject, Injectable } from '@angular/core';
import { ApiClient, backendUrl } from '../api/api-client';

const HEX_RADIX = 16;
const HEX_PAIR = 2;

/** Size and content hash of a file. */
interface Fingerprint {
  readonly size: number;
  readonly sha256: string;
}

/**
 * Hex text of a digest.
 *
 * @param buffer - Digest bytes.
 * @returns Lowercase hex.
 */
export function toHex(buffer: ArrayBuffer): string {
  return [...new Uint8Array(buffer)]
    .map((byte) => byte.toString(HEX_RADIX).padStart(HEX_PAIR, '0'))
    .join('');
}

/**
 * Index of the files whose size some library file already has.
 *
 * @param sizes - Size of each file.
 * @param candidates - Sizes found in the library.
 * @returns Positions worth hashing.
 */
export function candidateIndexes(
  sizes: readonly number[],
  candidates: readonly number[],
): number[] {
  const known = new Set(candidates);
  return sizes.flatMap((size, index) => (known.has(size) ? [index] : []));
}

/**
 * Exact duplicate check before upload: same size first (cheap), then SHA-256 of the content.
 * Hashing runs in the browser when Web Crypto is available (HTTPS or localhost), else on the server.
 */
@Injectable({ providedIn: 'root' })
export class DuplicateCheck {
  private readonly api = inject(ApiClient);

  /**
   * Library files identical to each file.
   *
   * @param files - Files about to be uploaded.
   * @returns Identical library paths per file (same order), empty lists when none.
   */
  async find(files: readonly Blob[]): Promise<string[][]> {
    const result: string[][] = files.map(() => []);
    const sizes = files.map((file) => file.size);
    const response = await this.api.post<{ sizes: number[] }>(
      backendUrl('/files/duplicates/sizes'),
      { sizes },
      { silent: true },
    );
    const indexes = candidateIndexes(sizes, response.sizes);
    if (indexes.length === 0) {
      return result;
    }
    const fingerprints: Fingerprint[] = [];
    for (const index of indexes) {
      const file = files[index];
      if (file !== undefined) {
        fingerprints.push({ size: file.size, sha256: await this.hash(file) });
      }
    }
    const { matches } = await this.api.post<{ matches: string[][] }>(
      backendUrl('/files/duplicates'),
      { files: fingerprints },
      { silent: true },
    );
    indexes.forEach((fileIndex, position) => {
      result[fileIndex] = matches[position] ?? [];
    });
    return result;
  }

  /**
   * SHA-256 of a file.
   *
   * @param file - File.
   * @returns Hex digest.
   */
  private async hash(file: Blob): Promise<string> {
    if (globalThis.isSecureContext && typeof crypto.subtle !== 'undefined') {
      return toHex(await crypto.subtle.digest('SHA-256', await file.arrayBuffer()));
    }
    const form = new FormData();
    form.append('file', file);
    const hashed = await this.api.post<{ sha256: string }>(
      backendUrl('/files/duplicates/hash'),
      form,
      { silent: true },
    );
    return hashed.sha256;
  }
}
