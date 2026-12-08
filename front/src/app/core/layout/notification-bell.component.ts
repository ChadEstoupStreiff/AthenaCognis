import { DatePipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import type { NotificationInboxItem } from '@domain/contracts';
import { ButtonModule } from 'primeng/button';
import { DialogModule } from 'primeng/dialog';
import type { Popover } from 'primeng/popover';
import { PopoverModule } from 'primeng/popover';
import { TooltipModule } from 'primeng/tooltip';
import { NotificationInbox } from '../notifications/notification-inbox';
import { notificationLook } from '../notifications/notification-look';

/** Sidebar bell with the in-app notifications. */
@Component({
  selector: 'ac-notification-bell',
  imports: [DatePipe, RouterLink, ButtonModule, DialogModule, PopoverModule, TooltipModule],
  template: `
    <button
      type="button"
      class="bell-button"
      [class.unread]="inbox.unread() > 0"
      pTooltip="Notifications"
      tooltipPosition="right"
      [attr.aria-label]="
        inbox.unread() > 0 ? inbox.unread() + ' unread notifications' : 'Notifications'
      "
      (click)="panel.toggle($event)"
    >
      <i class="pi pi-bell" aria-hidden="true"></i>
      @if (inbox.badge(); as badge) {
        <span class="count">{{ badge }}</span>
      }
    </button>
    <p-popover #panel>
      <div class="panel">
        <div class="panel-header">
          <h3>Notifications</h3>
          <div class="actions">
            @if (inbox.items().length > 0) {
              <p-button
                label="Clear all"
                size="small"
                severity="danger"
                [text]="true"
                (onClick)="inbox.clear()"
              />
            }
            <p-button
              label="Mark all read"
              size="small"
              [text]="true"
              [disabled]="inbox.unread() === 0"
              (onClick)="inbox.markRead()"
            />
            <p-button
              icon="pi pi-cog"
              size="small"
              [text]="true"
              routerLink="/settings"
              fragment="notifications"
              ariaLabel="Notification settings"
              (onClick)="panel.hide()"
            />
          </div>
        </div>
        @for (item of inbox.items(); track item.id) {
          <button
            type="button"
            class="item"
            [class.read]="item.is_read"
            [attr.data-priority]="item.priority"
            (click)="open(item, panel)"
          >
            @let look = lookOf(item.event);
            <span class="icon" [attr.data-tone]="look.tone" aria-hidden="true">
              <i [class]="look.icon"></i>
            </span>
            <span class="text">
              <strong>{{ item.title }}</strong>
              @if (item.body) {
                <small class="body">{{ item.body }}</small>
              }
              <small class="ac-muted">{{ item.created + 'Z' | date: 'short' }}</small>
            </span>
            <span class="dot" aria-hidden="true"></span>
          </button>
        } @empty {
          <small class="ac-muted">No notification yet.</small>
        }
      </div>
    </p-popover>
    <p-dialog
      [visible]="opened() !== null"
      (visibleChange)="$event || opened.set(null)"
      [modal]="true"
      [dismissableMask]="true"
      [style]="{ width: 'min(720px, 96vw)' }"
      appendTo="body"
    >
      @if (opened(); as item) {
        <ng-template #header>
          @let look = lookOf(item.event);
          <div class="full-header">
            <span class="icon" [attr.data-tone]="look.tone" aria-hidden="true">
              <i [class]="look.icon"></i>
            </span>
            <div class="full-title">
              <strong>{{ item.title }}</strong>
              <small class="ac-muted">{{ item.created + 'Z' | date: 'full' }}</small>
            </div>
          </div>
        </ng-template>
        <div class="full-body">
          @if (item.body) {
            <p>{{ item.body }}</p>
          } @else {
            <p class="ac-muted">No details.</p>
          }
        </div>
      }
    </p-dialog>
  `,
  styles: `
    .bell-button {
      position: relative;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      width: 40px;
      height: 40px;
      padding: 0;
      border: none;
      border-radius: 50%;
      background: transparent;
      color: var(--ac-muted);
      cursor: pointer;

      &:hover {
        background: var(--p-content-hover-background);
      }

      &:focus-visible {
        outline: 2px solid var(--p-primary-color);
        outline-offset: 1px;
      }

      &.unread {
        color: var(--p-primary-color);
      }
    }

    .count {
      position: absolute;
      top: 2px;
      right: 0;
      min-width: 17px;
      height: 17px;
      padding: 0 4px;
      border-radius: 999px;
      background: var(--p-primary-color);
      color: var(--p-primary-contrast-color);
      font-size: calc(10.5px * var(--ac-font-scale));
      font-weight: 700;
      line-height: 17px;
      text-align: center;
    }

    .panel {
      display: flex;
      flex-direction: column;
      gap: 6px;
      width: min(380px, 90vw);
      max-height: 70vh;
      overflow-y: auto;
    }

    .panel-header {
      display: flex;
      align-items: center;
      justify-content: space-between;
    }

    .actions {
      display: flex;
      align-items: center;
    }

    h3 {
      margin: 0;
      font-size: calc(11px * var(--ac-font-scale));
      letter-spacing: 0.06em;
      text-transform: uppercase;
      color: var(--ac-muted);
    }

    .item {
      display: flex;
      align-items: flex-start;
      gap: 10px;
      padding: 8px;
      border: none;
      border-radius: 8px;
      background: transparent;
      color: inherit;
      text-align: left;
      cursor: pointer;

      &:hover {
        background: var(--p-content-hover-background);
      }

      &.read {
        opacity: 0.6;

        .dot {
          visibility: hidden;
        }
      }

      &[data-priority='high'] .dot {
        background: var(--p-red-500);
      }

      &[data-priority='low'] .dot {
        background: var(--p-surface-400);
      }
    }

    .icon {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      width: 30px;
      height: 30px;
      border-radius: 50%;
      flex: none;
      color: var(--look);
      background: color-mix(in srgb, var(--look) 15%, transparent);
      font-size: calc(14px * var(--ac-font-scale));

      &[data-tone='blue'] {
        --look: var(--p-blue-500);
      }
      &[data-tone='purple'] {
        --look: var(--p-violet-500);
      }
      &[data-tone='orange'] {
        --look: var(--p-orange-500);
      }
      &[data-tone='red'] {
        --look: var(--p-red-500);
      }
      &[data-tone='green'] {
        --look: var(--p-green-500);
      }
      &[data-tone='teal'] {
        --look: var(--p-teal-500);
      }
      &[data-tone='yellow'] {
        --look: var(--p-yellow-500);
      }
      &[data-tone='gray'] {
        --look: var(--p-surface-500);
      }
    }

    .dot {
      width: 8px;
      height: 8px;
      margin: 6px 0 0 auto;
      border-radius: 50%;
      background: var(--p-primary-color);
      flex: none;
    }

    .text {
      display: flex;
      flex-direction: column;
      gap: 2px;
      min-width: 0;

      small {
        white-space: pre-line;
        overflow-wrap: anywhere;
        font-size: calc(12px * var(--ac-font-scale));
      }

      /* Long bodies (morning digest) stay short here: the full text opens on click. */
      .body {
        display: -webkit-box;
        -webkit-box-orient: vertical;
        -webkit-line-clamp: 3;
        overflow: hidden;
      }
    }

    .full-header {
      display: flex;
      align-items: center;
      gap: 12px;
      min-width: 0;
    }

    .full-title {
      display: flex;
      flex-direction: column;
      gap: 2px;
      min-width: 0;

      strong {
        font-size: calc(18px * var(--ac-font-scale));
        overflow-wrap: anywhere;
      }
    }

    .full-body {
      p {
        margin: 0;
        white-space: pre-line;
        overflow-wrap: anywhere;
        line-height: 1.6;
      }
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class NotificationBellComponent {
  protected readonly inbox = inject(NotificationInbox);
  protected readonly lookOf = notificationLook;
  /** Message shown in the detail popup, null when closed. */
  protected readonly opened = signal<NotificationInboxItem | null>(null);

  /**
   * Show a message in the detail popup and mark it read.
   *
   * @param item - Message.
   * @param panel - Bell popover, closed behind the popup.
   */
  protected async open(item: NotificationInboxItem, panel: Popover): Promise<void> {
    panel.hide();
    this.opened.set(item);
    if (!item.is_read) {
      await this.inbox.markRead([item.id]);
    }
  }
}
