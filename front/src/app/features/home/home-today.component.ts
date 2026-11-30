import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  linkedSignal,
  resource,
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { SelectButtonModule } from 'primeng/selectbutton';
import { TooltipModule } from 'primeng/tooltip';
import type { MailSummary } from '@domain/contracts';
import { addDays, formatLocalDate } from '@domain/time';
import { CatalogStore } from '../../core/catalog/catalog.store';
import { DashboardApi } from '../../core/dashboard/dashboard.api';
import { HomeFeedApi } from '../../core/dashboard/home-feed.api';
import { SettingsStore } from '../../core/settings/settings.store';
import { DataSync } from '../../core/state/data-sync.service';
import { FileCollectionComponent } from '../../shared/files/file-collection.component';
import { RelativeDatePipe } from '../../shared/pipes/relative-date.pipe';
import { TagChipComponent } from '../../shared/ui/tag-chip.component';
import {
  activityStrip,
  daySchedule,
  mailToHandle,
  mailWhen,
  missingDays,
  nowIndex,
  openTodos,
  stripSpan,
} from './home-feed';
import { dueTasks } from './home-model';

const WORK_DAYS = 5;
const PERCENT = 100;
const MAIL_ROWS = 6;
const TODO_ROWS = 6;
const CHAT_ROWS = 4;
const DUE_ROWS = 6;
const AGENDA_DAYS = 2;

/** File shelf of the Today tab. */
type Shelf = 'pinned' | 'opened' | 'added' | 'week';

/** Option of the file shelf selector. */
interface ShelfOption {
  readonly value: Shelf;
  readonly label: string;
  readonly icon: string;
}

/** Today tab of Home: focus counters, schedule, mail, tasks, activity, to-dos, conversations, files. */
@Component({
  selector: 'ac-home-today',
  imports: [
    FormsModule,
    RouterLink,
    SelectButtonModule,
    TooltipModule,
    FileCollectionComponent,
    RelativeDatePipe,
    TagChipComponent,
  ],
  templateUrl: './home-today.component.html',
  styleUrl: './home-today.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class HomeTodayComponent {
  private readonly dashboard = inject(DashboardApi);
  private readonly feed = inject(HomeFeedApi);
  private readonly settings = inject(SettingsStore);
  private readonly sync = inject(DataSync);
  private readonly catalog = inject(CatalogStore);

  protected readonly now = new Date();
  private readonly todayKey = formatLocalDate(this.now);
  private readonly tomorrowKey = formatLocalDate(addDays(this.now, 1));

  protected readonly today = resource({
    params: () => ({
      version: this.sync.version('files')() + this.sync.version('calendar')(),
      tasks: this.sync.version('tasks')(),
    }),
    loader: ({ abortSignal }) => this.dashboard.today(this.todayKey, abortSignal),
  });
  protected readonly agenda = resource({
    loader: ({ abortSignal }) => {
      const start = new Date(this.now.getFullYear(), this.now.getMonth(), this.now.getDate());
      return this.feed.agenda(start, addDays(start, AGENDA_DAYS), abortSignal);
    },
  });
  protected readonly mail = resource({
    params: () => this.sync.version('mail')(),
    loader: ({ abortSignal }) => this.feed.mail(abortSignal),
  });
  private readonly status = resource({
    params: () => this.sync.version('generation')(),
    loader: ({ abortSignal }) => {
      const span = stripSpan(this.now);
      return this.feed.dayStatus(span.first, span.last, abortSignal);
    },
  });
  private readonly chatList = resource({
    params: () => this.sync.version('chat')(),
    loader: ({ abortSignal }) => this.feed.chats(abortSignal),
  });

  protected readonly target = computed(() => this.settings.get('target_hourly_working_time'));
  protected readonly todayHours = computed(() =>
    (this.today.value()?.todayRecords ?? []).reduce((sum, record) => sum + record.hours, 0),
  );
  protected readonly weekHours = computed(() => this.today.value()?.weekHours ?? 0);
  protected readonly weekTarget = computed(() => this.target() * WORK_DAYS);
  protected readonly todayPercent = computed(() => this.ratio(this.todayHours(), this.target()));
  protected readonly weekPercent = computed(() => this.ratio(this.weekHours(), this.weekTarget()));

  protected readonly schedule = computed(() =>
    daySchedule(
      this.agenda.value() ?? [],
      this.today.value()?.todayRecords ?? [],
      this.todayKey,
      true,
    ),
  );
  protected readonly tomorrow = computed(() =>
    daySchedule(this.agenda.value() ?? [], [], this.tomorrowKey, false),
  );
  protected readonly nowAt = computed(() => nowIndex(this.schedule(), this.now));
  protected readonly hasAgenda = computed(() => this.agenda.value() !== null);

  protected readonly mailRows = computed(() =>
    mailToHandle(this.mail.value()?.messages ?? [], MAIL_ROWS),
  );
  protected readonly inboxUnread = computed(() => this.mail.value()?.unread.inbox ?? 0);
  protected readonly priorityUnread = computed(() => this.mail.value()?.unread.priority ?? 0);

  protected readonly due = computed(() => dueTasks(this.today.value()?.openTasks ?? [], this.now));
  protected readonly overdue = computed(() => this.due().filter((entry) => entry.days < 0).length);
  protected readonly dueRows = computed(() => this.due().slice(0, DUE_ROWS));

  protected readonly strip = computed(() => activityStrip(this.status.value() ?? [], this.now));
  protected readonly missing = computed(() => missingDays(this.strip()));

  protected readonly todos = computed(() =>
    openTodos(this.catalog.projectList(), (name) => this.catalog.projectColor(name)),
  );
  protected readonly todoRows = computed(() => this.todos().slice(0, TODO_ROWS));
  protected readonly chats = computed(() => (this.chatList.value() ?? []).slice(0, CHAT_ROWS));

  protected readonly shelves = computed<ShelfOption[]>(() => {
    const data = this.today.value();
    const label = (name: string, count: number): string => `${name} · ${String(count)}`;
    return [
      {
        value: 'pinned',
        label: label('Pinned', data?.pinned.length ?? 0),
        icon: 'pi pi-thumbtack',
      },
      {
        value: 'opened',
        label: label('Opened', data?.recentOpened.length ?? 0),
        icon: 'pi pi-eye',
      },
      {
        value: 'added',
        label: label('Added', data?.recentAdded.length ?? 0),
        icon: 'pi pi-upload',
      },
      {
        value: 'week',
        label: label('This week', data?.weekFiles.length ?? 0),
        icon: 'pi pi-calendar',
      },
    ];
  });
  protected readonly shelf = linkedSignal<Shelf>(() =>
    (this.today.value()?.pinned.length ?? 0) > 0 ? 'pinned' : 'opened',
  );
  protected readonly shelfPaths = computed<readonly string[]>(() => {
    const data = this.today.value();
    if (data === undefined) {
      return [];
    }
    const paths: Readonly<Record<Shelf, readonly string[]>> = {
      pinned: data.pinned,
      opened: data.recentOpened,
      added: data.recentAdded,
      week: data.weekFiles,
    };
    return paths[this.shelf()];
  });

  /**
   * Share of a target, capped at 100.
   *
   * @param value - Value.
   * @param goal - Target.
   * @returns Percentage.
   */
  private ratio(value: number, goal: number): number {
    return Math.min(PERCENT, (value / Math.max(goal, 1)) * PERCENT);
  }

  /**
   * Title of a message (AI preview title first).
   *
   * @param mail - Message.
   * @returns Title.
   */
  protected mailTitle(mail: MailSummary): string {
    return mail.preview_title ?? (mail.subject || '(no subject)');
  }

  /**
   * One-line gist of a message (AI preview first).
   *
   * @param mail - Message.
   * @returns Text.
   */
  protected mailGist(mail: MailSummary): string {
    return mail.preview_text ?? mail.summary ?? mail.snippet;
  }

  /**
   * Time of a message.
   *
   * @param mail - Message.
   * @returns Label.
   */
  protected mailTime(mail: MailSummary): string {
    return mailWhen(mail.date, this.now);
  }

  /**
   * Describe how far a due date is.
   *
   * @param days - Days until due (negative when overdue).
   * @returns Label.
   */
  protected dueLabel(days: number): string {
    if (days < 0) {
      return `${String(-days)}d late`;
    }
    return days === 0 ? 'Today' : days === 1 ? 'Tomorrow' : `In ${String(days)}d`;
  }
}
