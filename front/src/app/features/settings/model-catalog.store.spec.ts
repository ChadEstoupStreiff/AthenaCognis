import { TestBed } from '@angular/core/testing';
import { vi } from 'vitest';
import { ApiClient } from '../../core/api/api-client';
import { ModelCatalogStore, withCustomLists } from './model-catalog.store';

const LISTED = { text: ['m'], vision: [], transcription: [], error: null };

function storeWith(get: () => Promise<unknown>): ModelCatalogStore {
  TestBed.configureTestingModule({ providers: [{ provide: ApiClient, useValue: { get } }] });
  return TestBed.inject(ModelCatalogStore);
}

describe('Model catalog', () => {
  it('loads once for a provider without a list', async () => {
    const get = vi.fn().mockResolvedValue({ 'custom:a': LISTED });
    const store = storeWith(get);
    await store.ensureListed([]);
    expect(get).not.toHaveBeenCalled();
    await store.ensureListed(['custom:a']);
    await store.ensureListed(['custom:a']);
    expect(get).toHaveBeenCalledTimes(1);
    expect(get.mock.calls[0]?.[0]).toContain('/ai/models?scope=custom');
    expect(store.catalog()['custom:a']?.text).toEqual(['m']);
  });

  it('reloads custom lists without dropping the built-in ones', async () => {
    const get = vi
      .fn()
      .mockResolvedValueOnce({ Mistral: LISTED, 'custom:a': LISTED })
      .mockResolvedValueOnce({ 'custom:b': LISTED });
    const store = storeWith(get);
    await store.reload();
    await store.reloadCustom();
    expect(Object.keys(store.catalog()).sort()).toEqual(['Mistral', 'custom:b']);
    expect(store.reloads()).toBe(1);
  });

  it('replaces only the custom lists', () => {
    expect(withCustomLists({ Groq: LISTED, 'custom:old': LISTED }, {})).toEqual({ Groq: LISTED });
  });

  it('does not retry a failed load by itself', async () => {
    const get = vi.fn().mockRejectedValue(new Error('offline'));
    const store = storeWith(get);
    await store.ensureListed(['custom:a']);
    await store.ensureListed(['custom:a']);
    expect(get).toHaveBeenCalledTimes(1);
  });

  it('loads every list once per set of API keys', async () => {
    const get = vi.fn().mockResolvedValue({ Mistral: LISTED });
    const store = storeWith(get);
    await Promise.all([store.ensureLoaded('k1'), store.ensureLoaded('k1')]);
    await store.ensureLoaded('k1');
    expect(get).toHaveBeenCalledTimes(1);
    expect(store.catalog()['Mistral']?.text).toEqual(['m']);
    await store.ensureLoaded('k2');
    expect(get).toHaveBeenCalledTimes(2);
  });

  it('lets callers wait for the load in progress', async () => {
    let answer: (body: unknown) => void = () => undefined;
    const get = vi.fn().mockReturnValue(new Promise((resolve) => (answer = resolve)));
    const store = storeWith(get);
    void store.ensureLoaded('k');
    const waited = store.settled();
    expect(store.catalog()).toEqual({});
    answer({ Groq: LISTED });
    await waited;
    expect(store.catalog()['Groq']?.text).toEqual(['m']);
  });
});
