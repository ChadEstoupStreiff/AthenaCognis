import { TestBed } from '@angular/core/testing';
import { PHONE_QUERY, STACKED_QUERY, TABLET_QUERY, ViewportService } from './viewport.service';

/** Controllable stand-in for one media query. */
interface FakeQuery {
  readonly list: MediaQueryList;
  emit(matches: boolean): void;
}

/**
 * Build a media query list whose matches can be changed from the test.
 *
 * @param query - Media query text.
 * @param matches - Initial state.
 * @returns The list and a trigger for change events.
 */
function fakeQuery(query: string, matches: boolean): FakeQuery {
  const listeners = new Set<(event: MediaQueryListEvent) => void>();
  const list = {
    media: query,
    matches,
    addEventListener: (_: string, listener: (event: MediaQueryListEvent) => void): void => {
      listeners.add(listener);
    },
    removeEventListener: (_: string, listener: (event: MediaQueryListEvent) => void): void => {
      listeners.delete(listener);
    },
  } as unknown as MediaQueryList;
  return {
    list,
    emit: (next: boolean): void => {
      listeners.forEach((listener) => {
        listener({ matches: next } as MediaQueryListEvent);
      });
    },
  };
}

describe('ViewportService', () => {
  const original = Object.getOwnPropertyDescriptor(window, 'matchMedia');

  afterEach(() => {
    if (original === undefined) {
      Reflect.deleteProperty(window, 'matchMedia');
      return;
    }
    Object.defineProperty(window, 'matchMedia', original);
  });

  it('reports phone and tablet from media queries and follows changes', () => {
    const queries = new Map([
      [PHONE_QUERY, fakeQuery(PHONE_QUERY, false)],
      [TABLET_QUERY, fakeQuery(TABLET_QUERY, true)],
      [STACKED_QUERY, fakeQuery(STACKED_QUERY, true)],
    ]);
    Object.defineProperty(window, 'matchMedia', {
      configurable: true,
      value: (query: string): MediaQueryList | undefined => queries.get(query)?.list,
    });
    const viewport = TestBed.inject(ViewportService);
    expect(viewport.phone()).toBe(false);
    expect(viewport.tablet()).toBe(true);
    expect(viewport.handheld()).toBe(true);
    expect(viewport.stacked()).toBe(true);

    queries.get(TABLET_QUERY)?.emit(false);
    expect(viewport.handheld()).toBe(false);

    queries.get(PHONE_QUERY)?.emit(true);
    expect(viewport.phone()).toBe(true);
    expect(viewport.handheld()).toBe(true);
  });

  it('falls back to desktop where matchMedia is missing', () => {
    Object.defineProperty(window, 'matchMedia', { configurable: true, value: undefined });
    const viewport = TestBed.inject(ViewportService);
    expect(viewport.handheld()).toBe(false);
  });
});
