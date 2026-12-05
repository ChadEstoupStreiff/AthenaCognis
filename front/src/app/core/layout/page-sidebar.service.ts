import { computed, DestroyRef, inject, Injectable, signal, type Signal } from '@angular/core';

/** Sidebar a page folds away on small screens, reopened from the page bubble. */
export interface PageSidebar {
  /** Bubble label (also its accessible name). */
  readonly label: string;
  /** PrimeIcons class of the bubble. */
  readonly icon: string;
  /** Whether the sidebar is folded right now (the bubble shows only then). */
  readonly available: Signal<boolean>;
}

/** Main action of a page, shown as a bubble on phones and tablets (e.g. Compose in Mail). */
export interface PageAction {
  /** Accessible name. */
  readonly label: string;
  /** PrimeIcons class of the bubble. */
  readonly icon: string;
  /** Run the action. */
  readonly run: () => void;
  /** Whether the bubble shows right now. */
  readonly available: Signal<boolean>;
}

/** Handle a page keeps on its registered sidebar. */
export interface PageSidebarHandle {
  /** The folded sidebar is shown as a floating card. */
  readonly open: Signal<boolean>;
  /** Fold it again. */
  close(): void;
}

/** The current page's bubbles next to the app bubble: its foldable sidebar and its main action. */
@Injectable({ providedIn: 'root' })
export class PageSidebarService {
  /** Registered sidebars; the first available one gets the bubble. */
  private readonly sidebars = signal<readonly PageSidebar[]>([]);
  private readonly shown = signal(false);
  private readonly currentAction = signal<PageAction | null>(null);

  /** Page action offered right now, else `null`. */
  readonly action = computed(() => {
    const action = this.currentAction();
    return action?.available() === true ? action : null;
  });

  /** Sidebar offered right now (first registered one that is folded), else `null`. */
  readonly active = computed(() => this.sidebars().find((sidebar) => sidebar.available()) ?? null);
  /** The offered sidebar is open. */
  readonly open = computed(() => this.active() !== null && this.shown());

  /**
   * Offer a page sidebar (closes any open one).
   *
   * @param sidebar - Sidebar to offer.
   * @returns Function withdrawing it.
   */
  register(sidebar: PageSidebar): () => void {
    this.sidebars.update((list) => [...list, sidebar]);
    this.shown.set(false);
    return (): void => {
      this.sidebars.update((list) => list.filter((item) => item !== sidebar));
      this.shown.set(false);
    };
  }

  /**
   * Offer a page action (replaces the previous one).
   *
   * @param action - Action to offer.
   * @returns Function withdrawing it.
   */
  registerAction(action: PageAction): () => void {
    this.currentAction.set(action);
    return (): void => {
      if (this.currentAction() === action) {
        this.currentAction.set(null);
      }
    };
  }

  /**
   * Open or close the sidebar.
   *
   * @param open - New state.
   */
  setOpen(open: boolean): void {
    this.shown.set(open);
  }

  /** Flip the sidebar. */
  toggle(): void {
    this.shown.update((open) => !open);
  }
}

/**
 * Register the calling page's foldable sidebar for its lifetime (call in an injection context).
 *
 * @param label - Bubble label.
 * @param icon - PrimeIcons class.
 * @param available - Whether the sidebar is folded (bubble shown).
 * @returns Open state and a way to close it.
 */
export function pageSidebar(
  label: string,
  icon: string,
  available: Signal<boolean>,
): PageSidebarHandle {
  const service = inject(PageSidebarService);
  const sidebar: PageSidebar = { label, icon, available };
  inject(DestroyRef).onDestroy(service.register(sidebar));
  return {
    open: computed(() => service.active() === sidebar && service.open()),
    close: (): void => {
      if (service.active() === sidebar) {
        service.setOpen(false);
      }
    },
  };
}

/**
 * Register the calling page's main action bubble for its lifetime (call in an injection context).
 *
 * @param action - Action to offer.
 */
export function pageAction(action: PageAction): void {
  inject(DestroyRef).onDestroy(inject(PageSidebarService).registerAction(action));
}
