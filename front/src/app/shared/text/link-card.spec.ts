import { describe, expect, it } from 'vitest';
import { htmlElement, linkCardHtml, mountLinkCards } from './link-card';

describe('link cards', () => {
  it('writes a placeholder with a plain fallback link', () => {
    const html = linkCardHtml('/work?task=1', '<b>');
    expect(html).toContain('data-title="&lt;b&gt;"');
    expect(html).toContain('<a href="/work?task=1">&lt;b&gt;</a>');
  });

  it('mounts every placeholder, the root included', () => {
    const root = document.createElement('div');
    root.innerHTML = linkCardHtml('/mail?open=1', 'Hi') + linkCardHtml('/people/2', 'Ann');
    const mounted: string[] = [];
    const disposers = mountLinkCards(root, (_host, href, title) => {
      mounted.push(`${href} ${title}`);
      return () => undefined;
    });
    expect(mounted).toEqual(['/mail?open=1 Hi', '/people/2 Ann']);
    expect(disposers).toHaveLength(2);
    const single = htmlElement(linkCardHtml('/work?task=3', 'T'));
    expect(mountLinkCards(single, () => () => undefined)).toHaveLength(1);
  });
});
