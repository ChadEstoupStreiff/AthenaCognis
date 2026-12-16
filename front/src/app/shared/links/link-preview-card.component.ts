import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  input,
  resource,
} from '@angular/core';
import { LinkOpener } from '../../core/links/link-opener.service';
import { LinkPreviewService } from '../../core/links/link-preview.service';
import { FileCollectionComponent } from '../files/file-collection.component';
import { RelativeDatePipe } from '../pipes/relative-date.pipe';
import { appLinkKind } from '../text/app-links';
import { ContactAvatarComponent } from '../ui/contact-avatar.component';
import { MarkdownViewComponent } from '../ui/markdown-view.component';
import { PeopleStackComponent } from '../ui/people-stack.component';
import { RelationChipsComponent } from '../ui/relation-chips.component';
import { TagChipComponent } from '../ui/tag-chip.component';
import {
  durationMinutes,
  roleLine,
  speakerNames,
  taskPriority,
  todoProgress,
  transcriptStart,
} from './link-preview-model';

const FALLBACK_KIND = { icon: 'pi pi-link', label: 'Link' };
const DESCRIPTION_LINES = 3;
const AVATAR_SIZE = 40;

/**
 * Link preview card of an in-app item (`![title](/in-app/link)`) with its live details; files are
 * shown like a Library list row.
 */
@Component({
  selector: 'ac-link-preview-card',
  imports: [
    FileCollectionComponent,
    RelativeDatePipe,
    ContactAvatarComponent,
    MarkdownViewComponent,
    PeopleStackComponent,
    RelationChipsComponent,
    TagChipComponent,
  ],
  templateUrl: './link-preview-card.component.html',
  styleUrl: './link-preview-card.component.scss',
  host: { '(click)': 'open($event)' },
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class LinkPreviewCardComponent {
  private readonly previews = inject(LinkPreviewService);
  private readonly opener = inject(LinkOpener);

  /** In-app URL. */
  readonly href = input.required<string>();
  /** Title written in the Markdown. */
  readonly title = input('');

  protected readonly descriptionLines = DESCRIPTION_LINES;
  protected readonly avatarSize = AVATAR_SIZE;
  protected readonly kind = computed(() => appLinkKind(this.href()) ?? FALLBACK_KIND);
  protected readonly item = resource({
    params: () => this.href(),
    loader: ({ params }) => this.previews.preview(params),
  });
  protected readonly priority = taskPriority;
  protected readonly minutes = durationMinutes;
  protected readonly progress = todoProgress;
  protected readonly transcript = transcriptStart;
  protected readonly speakers = speakerNames;
  protected readonly roleLine = roleLine;

  /**
   * Open the item (files open from their own row).
   *
   * @param event - Click.
   */
  protected open(event: MouseEvent): void {
    event.preventDefault();
    if (this.item.value()?.kind !== 'file') {
      this.opener.open(this.href());
    }
  }
}
