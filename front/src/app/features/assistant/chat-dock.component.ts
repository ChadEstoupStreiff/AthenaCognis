import { ChangeDetectionStrategy, Component, computed, effect, inject } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { NavigationEnd, Router } from '@angular/router';
import { filter, map } from 'rxjs';
import { ButtonModule } from 'primeng/button';
import { TooltipModule } from 'primeng/tooltip';
import { ChatDock, isAssistantUrl } from '../../core/chat/chat-dock';
import { AssistantPage } from './assistant.page';

/** Floating assistant bottom right: launcher, then a panel to minimize or detach. */
@Component({
  selector: 'ac-chat-dock',
  imports: [ButtonModule, TooltipModule, AssistantPage],
  template: `
    @if (!onAssistantPage()) {
      @if (dock.started()) {
        <section
          class="panel ac-panel"
          [class.hidden]="!dock.expanded()"
          role="dialog"
          aria-label="Assistant"
        >
          <header class="bar">
            <p-button
              icon="pi pi-bars"
              [text]="!dock.listOpen()"
              [rounded]="true"
              severity="secondary"
              size="small"
              [pTooltip]="dock.listOpen() ? 'Hide conversations' : 'Show conversations'"
              ariaLabel="Conversations"
              [ariaPressed]="dock.listOpen()"
              (onClick)="dock.listOpen.set(!dock.listOpen())"
            />
            <strong>Assistant</strong>
            <span class="spacer"></span>
            <p-button
              icon="pi pi-window-maximize"
              [text]="true"
              [rounded]="true"
              severity="secondary"
              size="small"
              pTooltip="Open full screen"
              ariaLabel="Open full screen"
              [disabled]="dock.session() === undefined"
              (onClick)="dock.detach()"
            />
            <p-button
              icon="pi pi-minus"
              [text]="true"
              [rounded]="true"
              severity="secondary"
              size="small"
              pTooltip="Minimize"
              ariaLabel="Minimize"
              (onClick)="dock.minimize()"
            />
          </header>
          @defer {
            <ac-assistant-page
              class="body"
              [embedded]="true"
              [session]="dock.session()"
              [request]="dock.request()"
              [(listOpen)]="dock.listOpen"
              (sessionChange)="dock.session.set($event)"
            />
          } @loading {
            <p class="ac-muted loading"><i class="pi pi-spin pi-spinner"></i> Loading…</p>
          }
        </section>
      }
      <button
        type="button"
        class="launcher"
        [class.open]="dock.expanded()"
        [attr.aria-expanded]="dock.expanded()"
        [attr.aria-label]="dock.expanded() ? 'Minimize assistant' : 'Open assistant'"
        (click)="dock.toggle()"
      >
        <i
          [class]="dock.expanded() ? 'pi pi-chevron-down' : 'pi pi-comments'"
          aria-hidden="true"
        ></i>
      </button>
    }
  `,
  styles: `
    @use 'responsive' as r;

    $launcher-size: r.$launcher-size;
    $edge: r.$launcher-edge;

    .launcher {
      position: fixed;
      right: $edge;
      bottom: $edge;
      z-index: 1001;
      display: grid;
      place-items: center;
      width: $launcher-size;
      height: $launcher-size;
      border: none;
      border-radius: 50%;
      background: var(--p-primary-color);
      color: var(--p-primary-contrast-color);
      font-size: calc(20px * var(--ac-font-scale));
      box-shadow: 0 8px 24px rgb(0 0 0 / 0.25);
      cursor: pointer;
      transition: transform 0.15s ease;

      &:hover {
        transform: scale(1.06);
      }
    }

    .panel {
      position: fixed;
      right: $edge;
      bottom: calc(#{$edge} + #{$launcher-size} + 12px);
      z-index: 1001;
      display: flex;
      flex-direction: column;
      width: min(760px, calc(100vw - 2 * #{$edge}));
      height: min(800px, calc(100vh - #{$launcher-size} - 3 * #{$edge}));
      padding: 10px 12px 12px;
      box-shadow: 0 12px 40px rgb(0 0 0 / 0.25);
      animation: ac-card-rise 0.22s cubic-bezier(0.32, 0.72, 0, 1);

      &.hidden {
        display: none;
      }
    }

    .bar {
      display: flex;
      align-items: center;
      gap: 6px;
      padding-bottom: 8px;

      i {
        color: var(--p-primary-color);
      }
    }

    .spacer {
      flex: 1;
    }

    .body {
      display: block;
      flex: 1;
      min-height: 0;
    }

    .loading {
      margin: auto;
    }

    /* Phone and tablet: the dock's chat bubble replaces the launcher; the panel sits above the bubbles. */
    @include r.handheld {
      .launcher {
        display: none;
      }

      .panel {
        top: calc(#{r.$bubble-offset} + env(safe-area-inset-top));
        right: calc(#{r.$bubble-offset} + env(safe-area-inset-right));
        bottom: r.$above-dock;
        left: calc(#{r.$bubble-offset} + env(safe-area-inset-left));
        width: auto;
        height: auto;
        margin-inline: auto;

        @include r.tablet {
          width: 640px;
        }
      }
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class ChatDockComponent {
  private readonly router = inject(Router);
  protected readonly dock = inject(ChatDock);

  private readonly url = toSignal(
    this.router.events.pipe(
      filter((event) => event instanceof NavigationEnd),
      map((event) => event.urlAfterRedirects),
    ),
    { initialValue: this.router.url },
  );
  /** The full assistant page is open: the dock steps aside. */
  protected readonly onAssistantPage = computed(() => isAssistantUrl(this.router, this.url()));

  /** Remember the last page outside the assistant (docking from the full page returns there). */
  constructor() {
    effect(() => {
      if (!this.onAssistantPage()) {
        this.dock.returnUrl.set(this.url());
      }
    });
  }
}
