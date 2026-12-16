import {
  afterNextRender,
  ChangeDetectionStrategy,
  Component,
  computed,
  DestroyRef,
  effect,
  type ElementRef,
  inject,
  signal,
  untracked,
  viewChild,
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute } from '@angular/router';
import { IconFieldModule } from 'primeng/iconfield';
import { InputIconModule } from 'primeng/inputicon';
import { InputTextModule } from 'primeng/inputtext';
import { MessageModule } from 'primeng/message';
import { pageSidebar } from '../../core/layout/page-sidebar.service';
import { ViewportService } from '../../core/layout/viewport.service';
import { UpdateCheck } from '../../core/update/update-check';
import { AuthSectionComponent } from './sections/auth.section';
import { AssistantSectionComponent } from './sections/assistant.section';
import { DevicesSectionComponent } from './sections/devices.section';
import { GeneralSectionComponent } from './sections/general.section';
import { HomeSectionComponent } from './sections/home.section';
import { NotesSectionComponent } from './sections/notes.section';
import { LibrarySectionComponent } from './sections/library.section';
import { MailSectionComponent } from './sections/mail.section';
import { MeetingsSectionComponent } from './sections/meetings.section';
import { NavigationSectionComponent } from './sections/navigation.section';
import { NotificationsSectionComponent } from './sections/notifications.section';
import { ProjectsSectionComponent } from './sections/projects.section';
import { ProvidersSectionComponent } from './sections/providers.section';
import { RemoteAccessSectionComponent } from './sections/remote-access.section';
import { ResearchSectionComponent } from './sections/research.section';
import { TagsSectionComponent } from './sections/tags.section';
import { TelemetrySectionComponent } from './sections/telemetry.section';
import { TimeSectionComponent } from './sections/time.section';
import { WorkSectionComponent } from './sections/work.section';
import { AiRoutingState } from './ai-routing.state';
import { type FilterResult, filterSettings } from './settings-filter';
import { SettingsWriter } from './settings-writer';

/** Navigation entry of a section. */
interface SectionEntry {
  readonly id: string;
  readonly label: string;
  readonly icon: string;
}

/**
 * Sections in page order: general, devices, authentication, remote access, then one per page (rail order), then data
 * and privacy.
 */
const SECTIONS: readonly SectionEntry[] = [
  {
    id: 'general',
    label: 'General',
    icon: 'pi pi-sliders-h',
  },
  {
    id: 'devices',
    label: 'Devices',
    icon: 'pi pi-desktop',
  },
  {
    id: 'auth',
    label: 'Authentication',
    icon: 'pi pi-lock',
  },
  {
    id: 'remote',
    label: 'Remote access',
    icon: 'pi pi-globe',
  },
  {
    id: 'navigation',
    label: 'Sidebar',
    icon: 'pi pi-bars',
  },
  {
    id: 'providers',
    label: 'Providers',
    icon: 'pi pi-key',
  },
  {
    id: 'notifications',
    label: 'Notifications',
    icon: 'pi pi-bell',
  },
  {
    id: 'home',
    label: 'Home',
    icon: 'pi pi-home',
  },
  {
    id: 'notes',
    label: 'Post-it',
    icon: 'pi pi-pen-to-square',
  },
  {
    id: 'mail',
    label: 'Mail',
    icon: 'pi pi-envelope',
  },
  {
    id: 'library',
    label: 'Library',
    icon: 'pi pi-folder-open',
  },
  {
    id: 'meetings',
    label: 'Meetings',
    icon: 'pi pi-microphone',
  },
  {
    id: 'time',
    label: 'Time',
    icon: 'pi pi-calendar',
  },
  {
    id: 'work',
    label: 'Boards',
    icon: 'pi pi-th-large',
  },
  {
    id: 'projects',
    label: 'Projects',
    icon: 'pi pi-briefcase',
  },
  {
    id: 'research',
    label: 'Research',
    icon: 'pi pi-book',
  },
  {
    id: 'assistant',
    label: 'Assistant',
    icon: 'pi pi-comments',
  },
  { id: 'tags', label: 'Tags', icon: 'pi pi-tags' },
  {
    id: 'telemetry',
    label: 'Telemetry',
    icon: 'pi pi-chart-bar',
  },
];

/** Settings: every option on one scrollable page with anchors. */
@Component({
  selector: 'ac-settings-page',
  imports: [
    FormsModule,
    IconFieldModule,
    InputIconModule,
    InputTextModule,
    MessageModule,
    AuthSectionComponent,
    AssistantSectionComponent,
    DevicesSectionComponent,
    GeneralSectionComponent,
    HomeSectionComponent,
    LibrarySectionComponent,
    MailSectionComponent,
    MeetingsSectionComponent,
    NavigationSectionComponent,
    NotesSectionComponent,
    NotificationsSectionComponent,
    ProjectsSectionComponent,
    ProvidersSectionComponent,
    RemoteAccessSectionComponent,
    ResearchSectionComponent,
    TagsSectionComponent,
    TelemetrySectionComponent,
    TimeSectionComponent,
    WorkSectionComponent,
  ],
  providers: [SettingsWriter, AiRoutingState],
  templateUrl: './settings.page.html',
  styleUrl: './settings.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class SettingsPage {
  protected readonly updateCheck = inject(UpdateCheck);
  protected readonly sections = SECTIONS;
  /** Phone and portrait tablet: section shortcuts fold into the page bubble. */
  protected readonly sectionsNav = pageSidebar(
    'Sections',
    'pi pi-list',
    inject(ViewportService).stacked,
  );

  /** Text typed in the search bar. */
  protected readonly query = signal('');
  /** Outcome of the search, `null` while the search bar is empty. */
  protected readonly result = signal<FilterResult | null>(null);
  /** Navigation entries of the sections left by the search. */
  protected readonly shownSections = computed(() => {
    const found = this.result();
    return found === null ? SECTIONS : SECTIONS.filter((section) => found.sections.has(section.id));
  });

  private readonly destroyRef = inject(DestroyRef);
  private readonly sectionsRoot = viewChild.required<ElementRef<HTMLElement>>('sectionsRoot');
  /** Pending filtering pass (one per frame). */
  private frame: number | null = null;

  /** Scroll to the URL fragment section (`/settings#research`); filter on every query or DOM change. */
  constructor() {
    const fragment = inject(ActivatedRoute).snapshot.fragment;
    afterNextRender(() => {
      if (fragment !== null) {
        this.jump(fragment);
      }
      this.watchSections();
    });
    effect(() => {
      this.query();
      untracked(() => {
        this.scheduleFilter();
      });
    });
  }

  /**
   * Scroll to a section.
   *
   * @param id - Section id.
   */
  protected jump(id: string): void {
    this.sectionsNav.close();
    document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  /** Filter again when settings appear or change (lists loaded, toggles revealing rows). */
  private watchSections(): void {
    const observer = new MutationObserver(() => {
      if (this.query().trim() !== '') {
        this.scheduleFilter();
      }
    });
    observer.observe(this.sectionsRoot().nativeElement, {
      childList: true,
      subtree: true,
      characterData: true,
    });
    this.destroyRef.onDestroy(() => {
      observer.disconnect();
      this.cancelFilter();
    });
  }

  /** Run the filter on the next frame (several changes in a frame filter once). */
  private scheduleFilter(): void {
    if (this.frame !== null) {
      return;
    }
    this.frame = requestAnimationFrame(() => {
      this.frame = null;
      this.applyFilter();
    });
  }

  /** Drop a pending filtering pass. */
  private cancelFilter(): void {
    if (this.frame !== null) {
      cancelAnimationFrame(this.frame);
      this.frame = null;
    }
  }

  /** Hide the settings not matching the query and publish the outcome. */
  private applyFilter(): void {
    const query = this.query();
    const found = filterSettings(this.sectionsRoot().nativeElement, query);
    this.result.set(query.trim() === '' ? null : found);
  }
}
