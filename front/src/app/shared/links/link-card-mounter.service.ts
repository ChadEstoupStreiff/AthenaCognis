import {
  ApplicationRef,
  type ComponentRef,
  createComponent,
  EnvironmentInjector,
  inject,
  Injectable,
} from '@angular/core';
import type { LinkPreviewCardComponent } from './link-preview-card.component';

/** Start mounting cards a bit before they scroll into view. */
const VISIBILITY_MARGIN = '300px';

/**
 * Skeleton shown until a card is mounted and its item loaded (same markup as the card's own).
 *
 * @returns Skeleton element.
 */
export function linkCardSkeleton(): HTMLElement {
  const skeleton = document.createElement('div');
  skeleton.className = 'ac-link-skeleton';
  skeleton.setAttribute('aria-busy', 'true');
  skeleton.innerHTML =
    '<span class="ac-link-skeleton-tile"></span>' +
    '<span class="ac-link-skeleton-lines"><span></span><span></span></span>';
  return skeleton;
}

/**
 * Renders live link preview cards into plain DOM placeholders (Markdown views, rich editor).
 * Cards show a skeleton and only mount (and fetch) once near the viewport.
 */
@Injectable({ providedIn: 'root' })
export class LinkCardMounter {
  private readonly appRef = inject(ApplicationRef);
  private readonly injector = inject(EnvironmentInjector);

  /**
   * Show a skeleton in a placeholder and mount the card when it nears the viewport.
   *
   * @param host - Placeholder (emptied, then the card's host element).
   * @param href - In-app URL.
   * @param title - Title written in the Markdown.
   * @returns Disposer stopping the wait or destroying the card.
   */
  mount(host: HTMLElement, href: string, title: string): () => void {
    host.replaceChildren(linkCardSkeleton());
    let card: ComponentRef<LinkPreviewCardComponent> | null = null;
    let disposed = false;
    const observer = new IntersectionObserver(
      (entries) => {
        if (!entries.some((entry) => entry.isIntersecting)) {
          return;
        }
        observer.disconnect();
        void this.create(host, href, title).then((created) => {
          if (disposed) {
            this.destroy(created);
          } else {
            card = created;
          }
        });
      },
      { rootMargin: VISIBILITY_MARGIN },
    );
    observer.observe(host);
    return () => {
      disposed = true;
      observer.disconnect();
      if (card !== null) {
        this.destroy(card);
      }
    };
  }

  /**
   * Destroy a mounted card.
   *
   * @param card - Card.
   */
  private destroy(card: ComponentRef<LinkPreviewCardComponent>): void {
    this.appRef.detachView(card.hostView);
    card.destroy();
  }

  /**
   * Create the card component in its host. The component is loaded lazily: it renders Markdown
   * itself, so a static import would make Markdown view → mounter → card → Markdown view a cycle.
   *
   * @param host - Placeholder.
   * @param href - In-app URL.
   * @param title - Title written in the Markdown.
   * @returns Card.
   */
  private async create(
    host: HTMLElement,
    href: string,
    title: string,
  ): Promise<ComponentRef<LinkPreviewCardComponent>> {
    const { LinkPreviewCardComponent: component } = await import('./link-preview-card.component');
    host.replaceChildren();
    const card = createComponent(component, {
      environmentInjector: this.injector,
      hostElement: host,
    });
    card.setInput('href', href);
    card.setInput('title', title);
    this.appRef.attachView(card.hostView);
    return card;
  }
}
