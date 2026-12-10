import { Injectable } from '@angular/core';

const DB_NAME = 'athenacognis-meetings';
const DB_VERSION = 1;
const STORE = 'chunks';

/** Audio chunk kept in the browser until the server confirms it. */
export interface StoredChunk {
  readonly meetingId: string;
  readonly sequence: number;
  /** 16 kHz mono 16-bit PCM. */
  readonly data: ArrayBuffer;
}

/**
 * Wrap an IndexedDB request in a promise.
 *
 * @param request - Request.
 * @returns Its result.
 */
function settle<T>(request: IDBRequest<T>): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    request.onsuccess = (): void => {
      resolve(request.result);
    };
    request.onerror = (): void => {
      reject(request.error ?? new Error('IndexedDB request failed'));
    };
  });
}

/**
 * Wait for a transaction to commit.
 *
 * @param transaction - Transaction.
 * @returns Resolves on commit.
 */
function committed(transaction: IDBTransaction): Promise<void> {
  return new Promise<void>((resolve, reject) => {
    transaction.oncomplete = (): void => {
      resolve();
    };
    transaction.onerror = (): void => {
      reject(transaction.error ?? new Error('IndexedDB transaction failed'));
    };
    transaction.onabort = (): void => {
      reject(transaction.error ?? new Error('IndexedDB transaction aborted'));
    };
  });
}

/** Unsent meeting audio, durable across tab closes and crashes (IndexedDB). */
@Injectable({ providedIn: 'root' })
export class ChunkStore {
  private database: Promise<IDBDatabase> | null = null;

  /**
   * Open the database once.
   *
   * @returns Database.
   */
  private open(): Promise<IDBDatabase> {
    this.database ??= new Promise<IDBDatabase>((resolve, reject) => {
      const request = indexedDB.open(DB_NAME, DB_VERSION);
      request.onupgradeneeded = (): void => {
        request.result.createObjectStore(STORE, { keyPath: ['meetingId', 'sequence'] });
      };
      request.onsuccess = (): void => {
        resolve(request.result);
      };
      request.onerror = (): void => {
        reject(request.error ?? new Error('Cannot open IndexedDB'));
      };
    });
    return this.database;
  }

  /**
   * Save a chunk (resolves once durable).
   *
   * @param chunk - Chunk.
   */
  async put(chunk: StoredChunk): Promise<void> {
    const transaction = (await this.open()).transaction(STORE, 'readwrite', {
      durability: 'strict',
    });
    transaction.objectStore(STORE).put(chunk);
    await committed(transaction);
  }

  /**
   * Delete a confirmed chunk.
   *
   * @param meetingId - Meeting id.
   * @param sequence - Chunk number.
   */
  async delete(meetingId: string, sequence: number): Promise<void> {
    const transaction = (await this.open()).transaction(STORE, 'readwrite');
    transaction.objectStore(STORE).delete([meetingId, sequence]);
    await committed(transaction);
  }

  /**
   * Delete every chunk of a meeting (meeting deleted on the server).
   *
   * @param meetingId - Meeting id.
   */
  async deleteMeeting(meetingId: string): Promise<void> {
    const range = IDBKeyRange.bound([meetingId, 0], [meetingId, Number.MAX_SAFE_INTEGER]);
    const transaction = (await this.open()).transaction(STORE, 'readwrite');
    transaction.objectStore(STORE).delete(range);
    await committed(transaction);
  }

  /**
   * Get the oldest unsent chunk.
   *
   * @returns Chunk, `null` when every chunk was sent.
   */
  async oldest(): Promise<StoredChunk | null> {
    const store = (await this.open()).transaction(STORE, 'readonly').objectStore(STORE);
    const cursor = await settle(store.openCursor());
    return cursor === null ? null : (cursor.value as StoredChunk);
  }

  /**
   * Count the unsent chunks.
   *
   * @returns Chunk count.
   */
  async count(): Promise<number> {
    const store = (await this.open()).transaction(STORE, 'readonly').objectStore(STORE);
    return settle(store.count());
  }

  /**
   * List the meetings with unsent chunks and the highest chunk number of each.
   *
   * @returns Highest chunk number per meeting id.
   */
  async pending(): Promise<Map<string, number>> {
    const store = (await this.open()).transaction(STORE, 'readonly').objectStore(STORE);
    const keys = (await settle(store.getAllKeys())) as [string, number][];
    const highest = new Map<string, number>();
    for (const [meetingId, sequence] of keys) {
      highest.set(meetingId, Math.max(highest.get(meetingId) ?? -1, sequence));
    }
    return highest;
  }
}
