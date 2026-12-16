import { inject, Injectable } from '@angular/core';
import { Router } from '@angular/router';
import { isInternalLink, viewerPath } from '../../shared/text/markdown';
import { PeekService } from '../files/peek.service';

const WEB_LINK = /^(?:https?:|mailto:)/i;

/** Opens links from rendered Markdown, pills and preview cards. */
@Injectable({ providedIn: 'root' })
export class LinkOpener {
  private readonly router = inject(Router);
  private readonly peek = inject(PeekService);

  /**
   * Open a link: files in the Quick Look drawer, app routes in place, web links in a tab
   * (other schemes are ignored).
   *
   * @param href - Link URL.
   */
  open(href: string): void {
    const file = viewerPath(href);
    if (file !== null) {
      this.peek.open(file);
      return;
    }
    if (isInternalLink(href)) {
      void this.router.navigateByUrl(href);
      return;
    }
    if (WEB_LINK.test(href)) {
      window.open(href, '_blank', 'noopener');
    }
  }
}
