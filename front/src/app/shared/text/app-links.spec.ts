import { describe, expect, it } from 'vitest';
import { appLinkIcon } from './app-links';

describe('appLinkIcon', () => {
  it.each([
    ['/people/42', 'pi pi-users'],
    ['/projects/Alpha', 'pi pi-briefcase'],
    ['/library?tags=urgent&range=all', 'pi pi-hashtag'],
    ['/f/2026-11-24/notes/plan.md', 'pi pi-pen-to-square'],
    ['/f/2026-11-24/uploads/r.pdf', 'pi pi-file'],
    ['/mail?open=abc', 'pi pi-envelope'],
    ['/work', 'pi pi-check-square'],
    ['/meetings/m1', 'pi pi-microphone'],
    ['/time', 'pi pi-clock'],
  ])('gives %s the %s icon', (href, icon) => {
    expect(appLinkIcon(href)).toBe(icon);
  });

  it.each(['https://example.com', '//evil.com/people/1', '/library', '/mailbox', '/raw/a.png'])(
    'ignores %s',
    (href) => {
      expect(appLinkIcon(href)).toBeNull();
    },
  );
});
