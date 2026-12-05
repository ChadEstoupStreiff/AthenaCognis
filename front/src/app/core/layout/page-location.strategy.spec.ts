import { DOCUMENT, PlatformLocation } from '@angular/common';
import { TestBed } from '@angular/core/testing';
import { PageLocationStrategy, fromPageQuery, toPageQuery } from './page-location.strategy';

/** Recorded address of the fake platform. */
interface FakeAddress {
  pathname: string;
  search: string;
  hash: string;
  replaced: string | null;
}

/**
 * Build the strategy over a fake address and device class.
 *
 * @param url - Starting address.
 * @param handheld - Whether matchMedia reports a phone or tablet.
 * @returns The strategy and the fake address it writes to.
 */
function setup(
  url: string,
  handheld: boolean,
): { strategy: PageLocationStrategy; address: FakeAddress } {
  const parsed = new URL(url, 'http://host');
  const address: FakeAddress = {
    pathname: parsed.pathname,
    search: parsed.search,
    hash: parsed.hash,
    replaced: null,
  };
  const platform = {
    get pathname(): string {
      return address.pathname;
    },
    get search(): string {
      return address.search;
    },
    get hash(): string {
      return address.hash;
    },
    getBaseHrefFromDOM: (): string => '/',
    getState: (): unknown => null,
    replaceState: (_state: unknown, _title: string, next: string): void => {
      address.replaced = next;
    },
  };
  const view = { matchMedia: () => ({ matches: handheld }) };
  TestBed.configureTestingModule({
    providers: [
      PageLocationStrategy,
      { provide: PlatformLocation, useValue: platform },
      { provide: DOCUMENT, useValue: { defaultView: view, location: { origin: '' } } },
    ],
  });
  return { strategy: TestBed.inject(PageLocationStrategy), address };
}

describe('page query encoding', () => {
  it('moves the page into p and keeps other params', () => {
    expect(toPageQuery('/mail/42?folder=INBOX#top')).toBe('?p=mail/42&folder=INBOX#top');
  });

  it('keeps the home page bare', () => {
    expect(toPageQuery('/')).toBe('');
    expect(toPageQuery('/?q=x')).toBe('?q=x');
  });

  it('round-trips encoded segments', () => {
    const internal = '/viewer/a%20b?x=1';
    expect(fromPageQuery(toPageQuery(internal))).toBe(internal);
  });

  it('reads p wherever it sits', () => {
    expect(fromPageQuery('?x=1&p=work')).toBe('/work?x=1');
  });

  it('returns null without p', () => {
    expect(fromPageQuery('?x=1')).toBeNull();
  });
});

describe('PageLocationStrategy', () => {
  it('writes query-form addresses on handheld devices', () => {
    const { strategy } = setup('/', true);
    expect(strategy.prepareExternalUrl('/notes?id=3')).toBe('/?p=notes&id=3');
  });

  it('writes path addresses on desktop', () => {
    const { strategy } = setup('/', false);
    expect(strategy.prepareExternalUrl('/notes?id=3')).toBe('/notes?id=3');
  });

  it('reads either form', () => {
    expect(setup('/?p=mail/1&x=2#h', false).strategy.path(true)).toBe('/mail/1?x=2#h');
    TestBed.resetTestingModule();
    expect(setup('/mail/1?x=2', true).strategy.path()).toBe('/mail/1?x=2');
  });

  it('rewrites a path address to query form on handheld load', () => {
    expect(setup('/library?q=x', true).address.replaced).toBe('/?p=library&q=x');
  });

  it('rewrites a query address to path form on desktop load', () => {
    expect(setup('/?p=library', false).address.replaced).toBe('/library');
  });

  it('leaves a canonical address alone', () => {
    expect(setup('/?p=work', true).address.replaced).toBeNull();
    TestBed.resetTestingModule();
    expect(setup('/work', false).address.replaced).toBeNull();
  });
});
