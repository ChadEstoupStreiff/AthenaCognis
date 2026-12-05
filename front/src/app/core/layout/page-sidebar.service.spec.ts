import { ChangeDetectionStrategy, Component, signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { pageAction, pageSidebar, PageSidebarService } from './page-sidebar.service';

const folded = signal(true);
const composeShown = signal(true);
const composed: string[] = [];

/** Page registering a foldable sidebar. */
@Component({
  selector: 'ac-test-page',
  template: '',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
class TestPage {
  readonly sidebar = pageSidebar('Folders', 'pi pi-folder', folded);

  /** Register the page action. */
  constructor() {
    pageAction({
      label: 'Compose',
      icon: 'pi pi-pencil',
      run: () => composed.push('compose'),
      available: composeShown,
    });
  }
}

describe('PageSidebarService', () => {
  beforeEach(() => {
    folded.set(true);
  });

  it('offers the page sidebar while folded and opens, closes and toggles it', () => {
    const service = TestBed.inject(PageSidebarService);
    const page = TestBed.createComponent(TestPage).componentInstance;
    expect(service.active()?.label).toBe('Folders');
    expect(page.sidebar.open()).toBe(false);

    service.toggle();
    expect(page.sidebar.open()).toBe(true);
    page.sidebar.close();
    expect(service.open()).toBe(false);

    service.setOpen(true);
    folded.set(false);
    expect(service.active()).toBeNull();
    expect(page.sidebar.open()).toBe(false);
  });

  it('offers the page action while available', () => {
    const service = TestBed.inject(PageSidebarService);
    TestBed.createComponent(TestPage);
    service.action()?.run();
    expect(composed).toEqual(['compose']);
    composeShown.set(false);
    expect(service.action()).toBeNull();
    composeShown.set(true);
  });

  it('offers the first available of several sidebars', () => {
    const service = TestBed.inject(PageSidebarService);
    TestBed.createComponent(TestPage);
    const searchShown = signal(false);
    const unregister = service.register({
      label: 'Search',
      icon: 'pi pi-search',
      available: searchShown,
    });
    expect(service.active()?.label).toBe('Folders');
    folded.set(false);
    expect(service.active()).toBeNull();
    searchShown.set(true);
    expect(service.active()?.label).toBe('Search');
    unregister();
    expect(service.active()).toBeNull();
  });

  it('withdraws the sidebar and the action when the page is destroyed', () => {
    const service = TestBed.inject(PageSidebarService);
    const fixture = TestBed.createComponent(TestPage);
    fixture.destroy();
    expect(service.active()).toBeNull();
    expect(service.action()).toBeNull();
  });
});
