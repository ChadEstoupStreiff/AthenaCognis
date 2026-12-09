import { ownLink } from './markdown-view.component';

describe('ownLink', () => {
  /**
   * Build a card link wrapping a Markdown host that holds its own link.
   *
   * @returns The card, the host and the inner link.
   */
  function build(): { card: HTMLAnchorElement; host: HTMLElement; inner: HTMLAnchorElement } {
    const card = document.createElement('a');
    card.setAttribute('href', '/?p=projects/Alpha');
    const host = document.createElement('div');
    const paragraph = document.createElement('p');
    const inner = document.createElement('a');
    inner.setAttribute('href', '/notes');
    paragraph.append(inner);
    host.append(paragraph);
    card.append(host);
    return { card, host, inner };
  }

  it('returns a link rendered inside the Markdown', () => {
    const { host, inner } = build();
    expect(ownLink(inner, host)).toBe(inner);
  });

  it('ignores an enclosing card link (phone address form sent users home)', () => {
    const { host } = build();
    const text = host.querySelector('p');
    expect(ownLink(text, host)).toBeNull();
  });

  it('ignores non-element targets', () => {
    const { host } = build();
    expect(ownLink(null, host)).toBeNull();
  });
});
