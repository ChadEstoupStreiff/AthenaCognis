import { DOCUMENT, NgTemplateOutlet } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  input,
  linkedSignal,
  output,
  untracked,
} from '@angular/core';
import type { MailDetail } from '@domain/contracts';
import { ButtonModule } from 'primeng/button';
import { TooltipModule } from 'primeng/tooltip';
import { ContactAvatarComponent } from '../../shared/ui/contact-avatar.component';
import { type AttachmentPreviewKind, previewType } from './attachment-preview';
import { NotifyService } from '../../core/notify/notify.service';
import { copyEmail } from './mail-addresses.component';
import { MailFrameComponent } from './mail-frame.component';
import { collapseHtml, collapseText, type CollapseOptions, isEmptyBody } from './mail-body';
import { isForward } from './quoted-text';
import {
  avatarColorsOf,
  initialsOf,
  mailDateTime,
  mailTime,
  parseAddressList,
  senderLabel,
} from './mail-model';

/** Avatar size (px), matching `.avatar` in the styles. */
const AVATAR_SIZE = 34;
/** Prefix of the element id of a message card (scroll target). */
const CARD_ID_PREFIX = 'mail-card-';

/** Icon of each previewable attachment kind. */
const ATTACHMENT_ICONS: Readonly<Record<AttachmentPreviewKind, string>> = {
  image: 'pi pi-image',
  video: 'pi pi-video',
  audio: 'pi pi-volume-up',
  pdf: 'pi pi-file-pdf',
  text: 'pi pi-file',
};

/** Body shown in a card: HTML or plain text, signature and history cut or whole. */
export interface ShownBody {
  readonly html: string | null;
  readonly text: string;
  /** A signature was found (its "•••" button is shown). */
  readonly hasSignature: boolean;
  /** A quoted history was found (its "•••" button is shown). */
  readonly hasQuote: boolean;
}

/**
 * Body of a message with its signature and quoted history hidden unless opened
 * (forwards kept whole: their quoted part is the content).
 *
 * @param mail - Message.
 * @param options - Parts to detect and to show.
 * @returns Body to show.
 */
export function collapsedBody(mail: MailDetail, options: CollapseOptions): ShownBody {
  if (isForward(mail.subject)) {
    const html = mail.body_html;
    return { html, text: mail.body_text, hasSignature: false, hasQuote: false };
  }
  if (mail.body_html !== null) {
    const { main, ...found } = collapseHtml(mail.body_html, options);
    return { html: main, text: mail.body_text, ...found };
  }
  const { main, ...found } = collapseText(mail.body_text, options);
  return { html: null, text: main, ...found };
}

/**
 * Set with an id added, or removed when present.
 *
 * @param current - Ids.
 * @param id - Id flipped.
 * @returns New set.
 */
function toggled(current: ReadonlySet<string>, id: string): ReadonlySet<string> {
  const next = new Set(current);
  if (!next.delete(id)) {
    next.add(id);
  }
  return next;
}

/**
 * Messages of a conversation in display order.
 *
 * @param messages - Conversation, oldest first.
 * @param newestFirst - Newest message on top.
 * @returns Messages to show, top to bottom.
 */
export function displayOrder(
  messages: readonly MailDetail[],
  newestFirst: boolean,
): readonly MailDetail[] {
  return newestFirst ? [...messages].reverse() : messages;
}

/** Message picked in the conversation tree (a new object each click, so a repeat click scrolls again). */
export interface ThreadJump {
  readonly id: string;
  /** Border color (the message's lane in the tree). */
  readonly color: string;
}

/** Attachment chip clicked in a message card. */
export interface ThreadAttachment {
  readonly mail: MailDetail;
  readonly index: number;
}

/**
 * Key of one attachment in the downloading set.
 *
 * @param messageId - Message id.
 * @param index - Attachment position.
 * @returns Unique key.
 */
export function attachmentKey(messageId: string, index: number): string {
  return `${messageId}#${String(index)}`;
}

/**
 * Icon of an attachment chip.
 *
 * @param filename - File name.
 * @param isDownloading - Download in progress (spinner).
 * @returns PrimeIcons class (download icon when it has no preview).
 */
export function attachmentIcon(filename: string, isDownloading = false): string {
  if (isDownloading) {
    return 'pi pi-spin pi-spinner';
  }
  const kind = previewType(filename)?.kind;
  return kind === undefined ? 'pi pi-download' : ATTACHMENT_ICONS[kind];
}

/**
 * Tooltip of an attachment chip.
 *
 * @param filename - File name.
 * @returns What a click does.
 */
export function attachmentHint(filename: string): string {
  return `${previewType(filename) === null ? 'Download' : 'Preview'} ${filename}`;
}

/**
 * Element id of a message card.
 *
 * @param id - Message id.
 * @returns DOM id.
 */
export function cardId(id: string): string {
  return `${CARD_ID_PREFIX}${id}`;
}

/** Conversation as a feed of message cards, newest or oldest first (Spark style). */
@Component({
  selector: 'ac-mail-thread',
  imports: [
    ButtonModule,
    TooltipModule,
    ContactAvatarComponent,
    MailFrameComponent,
    NgTemplateOutlet,
  ],
  template: `
    <ng-template #addressList let-label="label" let-header="header">
      <span class="address-group"
        >{{ label }}
        @for (address of parseAddressList(header); track $index) {
          <button
            type="button"
            class="address"
            [pTooltip]="address.email + ' · click to copy'"
            (click)="copy(address.email, $event)"
            (keydown.enter)="$event.stopPropagation()"
          >
            {{ address.name || address.email }}</button
          >{{ $last ? '' : ',' }}
        }
      </span>
    </ng-template>
    <ol class="feed" aria-label="Conversation">
      @for (mail of ordered(); track mail.id) {
        <li
          class="card ac-panel"
          [id]="cardId(mail.id)"
          [class.opened]="mail.id === openedId()"
          [class.focused]="mail.id === jump()?.id"
          [style.--focus-color]="mail.id === jump()?.id ? jump()?.color : null"
          [class.collapsed]="!isExpanded(mail)"
        >
          <div
            class="card-head"
            role="button"
            tabindex="0"
            [attr.aria-expanded]="isExpanded(mail)"
            (click)="toggle(mail)"
            (keydown.enter)="toggle(mail)"
          >
            @if (mail.contact_id && mail.mailbox === 'inbox') {
              <ac-contact-avatar
                [contactId]="mail.contact_id"
                [name]="senderLabel(mail)"
                [size]="avatarSize"
              />
            } @else {
              <span
                class="avatar"
                [style.background]="avatarColorsOf(senderLabel(mail)).background"
                [style.color]="avatarColorsOf(senderLabel(mail)).color"
                >{{ initialsOf(senderLabel(mail)) }}</span
              >
            }
            <span class="who">
              <span class="who-line">
                <strong class="name">{{ senderLabel(mail) }}</strong>
                @if (isExpanded(mail)) {
                  <span class="to ac-muted">
                    <ng-container
                      [ngTemplateOutlet]="addressList"
                      [ngTemplateOutletContext]="{ label: 'to', header: mail.recipients }"
                    />
                    @if (mail.cc) {
                      <ng-container
                        [ngTemplateOutlet]="addressList"
                        [ngTemplateOutletContext]="{ label: 'cc', header: mail.cc }"
                      />
                    }
                  </span>
                }
              </span>
              @if (!isExpanded(mail)) {
                <span class="snippet ac-muted">{{ mail.snippet }}</span>
              }
            </span>
            @if (mail.attachments.length) {
              <i class="pi pi-paperclip ac-muted" title="Attachments"></i>
            }
            <time class="ac-muted" [title]="mailDateTime(mail.date)">{{
              mailTime(mail.date)
            }}</time>
          </div>

          @if (isExpanded(mail)) {
            <div class="card-body">
              @let shown = shownBody(mail);

              <ng-template #signatureToggle>
                @if (shown.hasSignature) {
                  <button
                    type="button"
                    class="quote-toggle signature-toggle"
                    [class.open]="signatureShown(mail)"
                    [attr.aria-expanded]="signatureShown(mail)"
                    [title]="signatureShown(mail) ? 'Hide signature' : 'Show signature'"
                    aria-label="Toggle signature"
                    (click)="toggleSignature(mail)"
                  >
                    <i class="pi pi-ellipsis-h"></i>
                  </button>
                }
              </ng-template>
              @if (isEmptyBody(mail)) {
                <p class="empty-body ac-muted">No content</p>
              } @else if (shown.html !== null) {
                <ac-mail-frame [html]="shown.html" [allowImages]="allowImages()">
                  <ng-container [ngTemplateOutlet]="signatureToggle" />
                </ac-mail-frame>
              } @else {
                <pre class="text">{{ shown.text }}</pre>
                <ng-container [ngTemplateOutlet]="signatureToggle" />
              }
              @if (shown.hasQuote) {
                <button
                  type="button"
                  class="quote-toggle"
                  [class.open]="quoteShown(mail)"
                  [attr.aria-expanded]="quoteShown(mail)"
                  [title]="quoteShown(mail) ? 'Hide quoted messages' : 'Show quoted messages'"
                  aria-label="Toggle quoted messages"
                  (click)="toggleQuote(mail)"
                >
                  <i class="pi pi-ellipsis-h"></i>
                </button>
              }
              @if (mail.attachments.length) {
                <div class="attachments" aria-label="Attachments">
                  @for (name of mail.attachments; track $index) {
                    @let isDownloading = downloading().has(attachmentKey(mail.id, $index));
                    <button
                      type="button"
                      class="attachment"
                      [title]="attachmentHint(name)"
                      [disabled]="isDownloading"
                      [attr.aria-busy]="isDownloading"
                      (click)="openAttachment.emit({ mail, index: $index })"
                    >
                      <i [class]="attachmentIcon(name, isDownloading)"></i>
                      <span>{{ name }}</span>
                    </button>
                  }
                </div>
              }
              <div class="card-actions">
                <p-button
                  icon="ac-icon ac-icon-reply"
                  [text]="true"
                  [rounded]="true"
                  severity="secondary"
                  pTooltip="Reply"
                  ariaLabel="Reply"
                  (onClick)="reply.emit(mail)"
                />
                <p-button
                  icon="ac-icon ac-icon-reply-all"
                  [text]="true"
                  [rounded]="true"
                  severity="secondary"
                  pTooltip="Reply all"
                  ariaLabel="Reply all"
                  (onClick)="replyAll.emit(mail)"
                />
                <p-button
                  icon="ac-icon ac-icon-forward"
                  [text]="true"
                  [rounded]="true"
                  severity="secondary"
                  pTooltip="Forward"
                  ariaLabel="Forward"
                  (onClick)="forward.emit(mail)"
                />
              </div>
            </div>
          }
        </li>
      }
    </ol>
  `,
  styles: `
    @use 'responsive' as r;
    .feed {
      display: flex;
      flex-direction: column;
      gap: 12px;
      margin: 0;
      padding: 0;
      list-style: none;
    }
    .card {
      padding: 14px 16px;
      scroll-margin-top: 12px;
    }
    .card.opened {
      border-color: color-mix(in srgb, var(--p-primary-color) 45%, var(--ac-panel-border));
    }
    .card.focused {
      border-color: var(--focus-color, var(--p-primary-color));
      box-shadow:
        0 0 0 1px var(--focus-color, var(--p-primary-color)),
        var(--ac-shadow);
    }
    .card-head {
      display: flex;
      align-items: center;
      gap: 10px;
      min-width: 0;
      cursor: pointer;

      time {
        flex: none;
        margin-left: auto;
        font-size: calc(12px * var(--ac-font-scale));
      }
    }
    .avatar {
      display: inline-flex;
      flex: none;
      align-items: center;
      justify-content: center;
      width: 34px;
      height: 34px;
      border-radius: 50%;
      font-size: calc(13px * var(--ac-font-scale));
      font-weight: 600;
    }
    .who {
      display: flex;
      flex: 1;
      flex-direction: column;
      min-width: 0;
    }
    .who-line {
      display: flex;
      align-items: baseline;
      gap: 6px;
      min-width: 0;
    }
    .name {
      flex: none;
    }
    .to,
    .snippet {
      overflow: hidden;
      white-space: nowrap;
      text-overflow: ellipsis;
      font-size: calc(13px * var(--ac-font-scale));
    }
    .to {
      white-space: normal;
    }
    .address-group + .address-group {
      margin-left: 8px;
    }
    .address {
      padding: 0;
      border: 0;
      background: none;
      color: var(--p-primary-color);
      font: inherit;
      cursor: pointer;

      &:hover {
        text-decoration: underline;
      }
    }
    .card-body {
      display: flex;
      flex-direction: column;
      gap: 10px;
      margin-top: 12px;
      padding-left: 44px;
    }
    .empty-body {
      margin: 0;
      font-style: italic;
    }
    .text {
      margin: 0;
      font-family: inherit;
      font-size: calc(14px * var(--ac-font-scale));
      line-height: 1.55;
      white-space: pre-wrap;
      word-break: break-word;
    }
    .quote-toggle {
      align-self: flex-start;
      display: inline-flex;
      padding: 0 8px;
      border: 0;
      border-radius: 6px;
      background: var(--p-content-hover-background);
      color: var(--ac-muted);
      cursor: pointer;

      &:hover,
      &.open {
        color: var(--p-primary-color);
      }
    }
    .signature-toggle {
      margin-top: 1.5em;
    }
    ac-mail-frame .signature-toggle {
      margin: 1.5em 0 8px 8px;
    }
    .attachments {
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
      font-size: calc(12px * var(--ac-font-scale));
    }
    .attachment {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      max-width: 260px;
      padding: 4px 10px;
      border: 1px solid var(--ac-panel-border);
      border-radius: 999px;
      background: none;
      color: inherit;
      font: inherit;
      cursor: pointer;

      span {
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
      }

      &:hover {
        border-color: var(--p-primary-color);
      }

      &:disabled {
        cursor: progress;
      }
    }
    .card-actions {
      display: flex;
      justify-content: flex-end;
      gap: 2px;
    }
    @media (max-width: 720px) {
      .card-body {
        padding-left: 0;
      }
    }
    @include r.phone {
      .who-line {
        flex-wrap: wrap;
      }
      .name {
        flex: 0 1 auto;
        min-width: 0;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
      }
      .to {
        flex-basis: 100%;
      }
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class MailThreadComponent {
  /** Messages of the conversation, oldest first. */
  readonly messages = input.required<readonly MailDetail[]>();
  /** Message the conversation was opened from (expanded and scrolled to). */
  readonly openedId = input.required<string>();
  /** Load remote images. */
  readonly allowImages = input(false);
  /** Newest message on top (Settings → Mail), else oldest first. */
  readonly newestFirst = input(true);
  /** Hide signatures behind the "•••" button (Settings → Mail). */
  readonly collapseSignature = input(false);
  /** Message picked in the conversation tree: expanded, scrolled to, outlined in its lane color. */
  readonly jump = input<ThreadJump | null>(null);
  /** Reply to one message. */
  readonly reply = output<MailDetail>();
  /** Reply to everyone in To and Cc. */
  readonly replyAll = output<MailDetail>();
  /** Forward one message. */
  readonly forward = output<MailDetail>();
  /** Attachments being downloaded ({@link attachmentKey}), shown with a spinner. */
  readonly downloading = input<ReadonlySet<string>>(new Set());
  /** Attachment chip clicked. */
  readonly openAttachment = output<ThreadAttachment>();

  private readonly document = inject(DOCUMENT);
  private readonly notify = inject(NotifyService);
  /** Cards opened or closed by hand, reset for each conversation. */
  private readonly toggled = linkedSignal<string, ReadonlyMap<string, boolean>>({
    source: this.openedId,
    computation: () => new Map(),
  });
  /** Messages in display order. */
  protected readonly ordered = computed(() => displayOrder(this.messages(), this.newestFirst()));
  /** Newest message of the conversation (expanded by default). */
  private readonly newestId = computed(() => this.messages().at(-1)?.id ?? null);
  /** Messages whose quoted history is shown, reset for each conversation. */
  private readonly quotesShown = linkedSignal<string, ReadonlySet<string>>({
    source: this.openedId,
    computation: () => new Set(),
  });
  /** Messages whose signature is shown, reset for each conversation. */
  private readonly signaturesShown = linkedSignal<string, ReadonlySet<string>>({
    source: this.openedId,
    computation: () => new Set(),
  });
  /** Shown bodies, parsed again only when the conversation or a toggle changes. */
  private readonly shownBodies = computed(
    () =>
      new Map(this.messages().map((mail) => [mail.id, collapsedBody(mail, this.optionsOf(mail))])),
  );
  /** Conversation already scrolled to its opened message. */
  private scrolledFor: string | null = null;

  protected readonly avatarSize = AVATAR_SIZE;
  protected readonly senderLabel = senderLabel;
  protected readonly initialsOf = initialsOf;
  protected readonly avatarColorsOf = avatarColorsOf;
  protected readonly mailTime = mailTime;
  protected readonly mailDateTime = mailDateTime;
  protected readonly attachmentIcon = attachmentIcon;
  protected readonly attachmentHint = attachmentHint;
  protected readonly attachmentKey = attachmentKey;
  protected readonly cardId = cardId;
  protected readonly isEmptyBody = isEmptyBody;
  protected readonly parseAddressList = parseAddressList;

  /** Scroll to the opened message once loaded, and to messages picked in the tree. */
  constructor() {
    effect(() => {
      const opened = this.openedId();
      const isThread = this.messages().length > 1;
      untracked(() => {
        this.scrollToOpened(opened, isThread);
      });
    });
    effect(() => {
      const jump = this.jump();
      if (jump !== null) {
        untracked(() => {
          this.goTo(jump.id);
        });
      }
    });
  }

  /**
   * Whether a card shows its body: opened and newest messages by default.
   *
   * @param mail - Message.
   * @returns True when expanded.
   */
  protected isExpanded(mail: MailDetail): boolean {
    return (
      this.toggled().get(mail.id) ?? (mail.id === this.openedId() || mail.id === this.newestId())
    );
  }

  /**
   * Expand or collapse a card.
   *
   * @param mail - Message.
   */
  protected toggle(mail: MailDetail): void {
    const expanded = !this.isExpanded(mail);
    this.toggled.update((current) => new Map(current).set(mail.id, expanded));
  }

  /**
   * Body shown in a card: without signature and history unless the reader opened them.
   *
   * @param mail - Message.
   * @returns Shown body.
   */
  protected shownBody(mail: MailDetail): ShownBody {
    return this.shownBodies().get(mail.id) ?? collapsedBody(mail, this.optionsOf(mail));
  }

  /**
   * Parts of a message to detect and to show.
   *
   * @param mail - Message.
   * @returns Collapse options.
   */
  private optionsOf(mail: MailDetail): CollapseOptions {
    return {
      signature: this.collapseSignature(),
      showSignature: this.signatureShown(mail),
      showQuote: this.quoteShown(mail),
    };
  }

  /**
   * Whether the quoted history of a message is shown.
   *
   * @param mail - Message.
   * @returns True when shown.
   */
  protected quoteShown(mail: MailDetail): boolean {
    return this.quotesShown().has(mail.id);
  }

  /**
   * Whether the signature of a message is shown.
   *
   * @param mail - Message.
   * @returns True when shown.
   */
  protected signatureShown(mail: MailDetail): boolean {
    return this.signaturesShown().has(mail.id);
  }

  /**
   * Show or hide the quoted history of a message.
   *
   * @param mail - Message.
   */
  protected toggleQuote(mail: MailDetail): void {
    this.quotesShown.update((current) => toggled(current, mail.id));
  }

  /**
   * Show or hide the signature of a message.
   *
   * @param mail - Message.
   */
  protected toggleSignature(mail: MailDetail): void {
    this.signaturesShown.update((current) => toggled(current, mail.id));
  }

  /**
   * Copy an address clicked in a card header (the card stays as it is).
   *
   * @param email - Address.
   * @param event - Click, kept from toggling the card.
   */
  protected copy(email: string, event: Event): void {
    event.stopPropagation();
    void copyEmail(email, this.notify);
  }

  /**
   * Expand a message picked in the tree and scroll its card into view.
   *
   * @param id - Message id.
   */
  private goTo(id: string): void {
    this.toggled.update((current) => new Map(current).set(id, true));
    setTimeout(() => {
      this.document
        .getElementById(cardId(id))
        ?.scrollIntoView({ block: 'start', behavior: 'smooth' });
    });
  }

  /**
   * Bring the opened card into view, once per conversation.
   *
   * @param opened - Opened message id.
   * @param isThread - The conversation has more than one message.
   */
  private scrollToOpened(opened: string, isThread: boolean): void {
    if (!isThread || this.scrolledFor === opened) {
      return;
    }
    this.scrolledFor = opened;
    setTimeout(() => {
      this.document.getElementById(cardId(opened))?.scrollIntoView({ block: 'start' });
    });
  }
}
