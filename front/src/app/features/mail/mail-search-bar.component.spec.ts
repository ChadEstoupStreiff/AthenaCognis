import { TestBed } from '@angular/core/testing';
import type { MailAddressSuggestion } from '@domain/contracts';
import { MailApi } from '../../core/mail/mail.api';
import { MailSearchBarComponent } from './mail-search-bar.component';

const ANN: MailAddressSuggestion = {
  email: 'ann@x.org',
  name: 'Ann Lee',
  count: 3,
  last_date: '2026-12-01',
};

describe('MailSearchBarComponent', () => {
  let element: HTMLElement;
  let component: MailSearchBarComponent;
  let input: HTMLInputElement;

  /**
   * Type text in the input.
   *
   * @param text - New input value.
   */
  function type(text: string): void {
    input.value = text;
    input.dispatchEvent(new Event('input'));
    TestBed.tick();
  }

  /**
   * Press a key in the input.
   *
   * @param key - Key name.
   */
  function press(key: string): void {
    input.dispatchEvent(new KeyboardEvent('keydown', { key, cancelable: true }));
    TestBed.tick();
  }

  /**
   * Text of the pills.
   *
   * @returns One string per pill.
   */
  function pills(): string[] {
    return [...element.querySelectorAll('.bar .pill')].map((pill) =>
      pill.textContent.replace(/\s+/gu, ' ').trim(),
    );
  }

  beforeEach(() => {
    localStorage.clear();
    TestBed.configureTestingModule({
      providers: [
        { provide: MailApi, useValue: { suggestAddresses: () => Promise.resolve([ANN]) } },
      ],
    });
    const fixture = TestBed.createComponent(MailSearchBarComponent);
    element = fixture.nativeElement as HTMLElement;
    component = fixture.componentInstance;
    TestBed.tick();
    const found = element.querySelector('input');
    if (found === null) {
      throw new Error('no input');
    }
    input = found;
    input.dispatchEvent(new Event('focus'));
  });

  it('turns a finished operator into an inline pill', () => {
    type('invoice is:unread ');
    expect(pills()).toEqual(['is:unread']);
    expect(input.value).toBe('invoice ');
    expect(component.query()).toBe('is:unread invoice');
  });

  it('completes from: with addresses seen in mail', async () => {
    vi.useFakeTimers();
    type('from:an');
    await vi.advanceTimersByTimeAsync(200);
    vi.useRealTimers();
    await new Promise((resolve) => setTimeout(resolve));
    TestBed.tick();
    const row = element.querySelector('.suggestions li.active');
    expect(row?.textContent).toContain('ann@x.org');
    press('Enter');
    expect(pills()).toEqual([expect.stringContaining('from:ann@x.org')]);
    expect(component.query()).toBe('from:ann@x.org');
  });

  it('edits the last pill on backspace and adopts outside queries', () => {
    component.query.set('from:bob has:attachment march');
    TestBed.tick();
    expect(pills()).toHaveLength(2);
    expect(input.value).toBe('march');
    type('');
    press('Backspace');
    expect(input.value).toBe('has:attachment');
    expect(pills()).toHaveLength(1);
  });
});
