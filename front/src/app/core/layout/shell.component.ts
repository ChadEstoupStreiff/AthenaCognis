import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  Injector,
  signal,
} from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { NavigationEnd, Router, RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { filter, map } from 'rxjs';
import type { MenuItem } from 'primeng/api';
import { ButtonModule } from 'primeng/button';
import { MenuModule } from 'primeng/menu';
import { TooltipModule } from 'primeng/tooltip';
import { ChatDockComponent } from '../../features/assistant/chat-dock.component';
import { DropOverlayComponent } from '../../features/capture/drop-overlay.component';
import { UploadDialogComponent } from '../../features/capture/upload-dialog.component';
import { VoiceDockComponent } from '../../features/capture/voice-dock.component';
import { FilePeekComponent } from '../../features/viewer/file-peek.component';
import { persistedWidth } from '../../shared/ui/persisted-width';
import { ResizeHandleComponent } from '../../shared/ui/resize-handle.component';
import { CaptureService } from '../capture/capture.service';
import { ChatDock, isAssistantUrl } from '../chat/chat-dock';
import { SettingsStore } from '../settings/settings.store';
import { fileKindOf, fileNameOf, FILE_KIND_ICONS } from '@domain/files';
import { viewerCommands } from '../../shared/files/file-row';
import { LastOpenedService } from '../files/last-opened.service';
import { MailBadge } from '../mail/mail-badge';
import { RecordingState } from '../meetings/recording-state';
import { UpdateCheck } from '../update/update-check';
import { PeekService } from '../files/peek.service';
import { ShortcutService } from '../shortcuts/shortcut.service';
import { TelemetryConsentComponent } from '../telemetry/telemetry-consent.component';
import { TelemetryService } from '../telemetry/telemetry.service';
import { ThemeService } from '../theme/theme.service';
import { CommandPaletteComponent } from './command-palette.component';
import { JobsIndicatorComponent } from './jobs-indicator.component';
import { NotificationBellComponent } from './notification-bell.component';
import { arrangeNav, MAIN_NAV, NAV_HIDDEN_KEY, NAV_ORDER_KEY, SETTINGS_NAV } from './nav-items';
import { type PageAction, PageSidebarService } from './page-sidebar.service';
import { PaletteService } from './palette.service';
import { ViewportService } from './viewport.service';

const MAIL_ROUTE = '/mail';
const MEETINGS_ROUTE = '/meetings';
/** Lets the first page render before loading the meeting audio sender. */
const CHUNK_SENDER_DELAY_MS = 2000;
const THEME_ICONS = { light: 'pi pi-sun', dark: 'pi pi-moon', system: 'pi pi-desktop' } as const;
const RAIL_WIDTH_KEY = 'ac.shell.railWidth';
const RAIL_DEFAULT_WIDTH = 232;
const RAIL_MIN_WIDTH = 200;
const RAIL_MAX_WIDTH = 400;
/** Drag distance past the minimum (or open from collapsed) that toggles the rail. */
const RAIL_SNAP_DISTANCE = 40;
/** Rail width transition length; keep in sync with `.shell` transition in shell.component.scss. */
const RAIL_TRANSITION_MS = 200;

/** Application frame: navigation rail, top bar and routed content. */
@Component({
  selector: 'ac-shell',
  imports: [
    RouterOutlet,
    RouterLink,
    RouterLinkActive,
    ButtonModule,
    MenuModule,
    TooltipModule,
    CommandPaletteComponent,
    JobsIndicatorComponent,
    NotificationBellComponent,
    UploadDialogComponent,
    DropOverlayComponent,
    VoiceDockComponent,
    FilePeekComponent,
    TelemetryConsentComponent,
    ResizeHandleComponent,
    ChatDockComponent,
  ],
  templateUrl: './shell.component.html',
  styleUrls: ['./shell.component.scss', './shell-handheld.component.scss'],
  changeDetection: ChangeDetectionStrategy.OnPush,
  host: { '(document:keydown.escape)': 'closeMenu()' },
})
export class ShellComponent {
  private readonly router = inject(Router);
  protected readonly theme = inject(ThemeService);
  protected readonly palette = inject(PaletteService);
  protected readonly capture = inject(CaptureService);
  protected readonly peek = inject(PeekService);
  private readonly lastOpened = inject(LastOpenedService);
  protected readonly telemetry = inject(TelemetryService);
  protected readonly mailBadge = inject(MailBadge);
  /** Checks GitHub once per page load; drives the dot on Settings. */
  protected readonly updateCheck = inject(UpdateCheck);
  protected readonly mailRoute = MAIL_ROUTE;
  /** Drives the REC badge on Meetings while a recording runs, on any page. */
  protected readonly recorder = inject(RecordingState);
  protected readonly meetingsRoute = MEETINGS_ROUTE;

  private readonly settings = inject(SettingsStore);
  protected readonly viewport = inject(ViewportService);
  /** Sidebar the current page folds into the bubble next to the app bubble. */
  protected readonly pageSidebar = inject(PageSidebarService);
  /** Floating assistant: its toggle replaces the logo bubble on phones and tablets. */
  protected readonly chatDock = inject(ChatDock);
  /** Current URL, updated after each navigation. */
  private readonly url = toSignal(
    this.router.events.pipe(
      filter((event) => event instanceof NavigationEnd),
      map((event) => event.urlAfterRedirects),
    ),
    { initialValue: this.router.url },
  );
  /** The full assistant page is open (the chat bubble gives way to the logo). */
  protected readonly onAssistantPage = computed(() => isAssistantUrl(this.router, this.url()));

  /** Rail sections in the user's order, hidden ones removed (still reachable by ⌘K and `g` keys). */
  protected readonly mainNav = computed(() =>
    arrangeNav(MAIN_NAV, this.settings.list(NAV_ORDER_KEY), this.settings.list(NAV_HIDDEN_KEY)),
  );
  protected readonly settingsNav = SETTINGS_NAV;
  /** Phone menu sheet: every visible section, then Settings. */
  protected readonly sheetNav = computed(() => [...this.mainNav(), SETTINGS_NAV]);
  /** Phone menu sheet visibility. */
  protected readonly moreOpen = signal(false);
  /** Something inside the phone menu needs attention (unread mail, new version, recording). */
  protected readonly menuBadge = computed(
    () => this.mailBadge.text() !== null || this.updateCheck.available() || this.recorder.active(),
  );
  protected readonly collapsed = signal(false);
  /** Icon-only content; lags `collapsed` on expand so labels appear once the rail is wide. */
  protected readonly compact = signal(false);
  protected readonly railWidth = persistedWidth(RAIL_WIDTH_KEY, RAIL_DEFAULT_WIDTH);
  protected readonly railMinWidth = RAIL_MIN_WIDTH;
  protected readonly railMaxWidth = RAIL_MAX_WIDTH;
  protected readonly railSnapDistance = RAIL_SNAP_DISTANCE;
  protected readonly themeIcon = computed(() => THEME_ICONS[this.theme.mode()]);
  protected readonly lastFile = computed(() => {
    const path = this.lastOpened.path();
    return path === null
      ? null
      : {
          name: fileNameOf(path),
          icon: FILE_KIND_ICONS[fileKindOf(path)],
          commands: viewerCommands(path),
        };
  });
  protected readonly isMac = /Mac|iPhone|iPad/.test(navigator.userAgent);
  protected readonly newItems: MenuItem[] = [
    {
      label: 'Post-it',
      icon: 'pi pi-pen-to-square',
      command: (): void => void this.router.navigate(['/notes'], { queryParams: { create: '1' } }),
    },
    {
      label: 'Upload files',
      icon: 'pi pi-cloud-upload',
      command: (): void => {
        this.capture.openUpload();
      },
    },
    {
      label: 'Voice memo',
      icon: 'pi pi-microphone',
      command: (): void => {
        this.capture.openVoice();
      },
    },
    { separator: true },
    {
      label: 'Time entry',
      icon: 'pi pi-clock',
      command: (): void => void this.router.navigate(['/time'], { queryParams: { log: '1' } }),
    },
    {
      label: 'Task',
      icon: 'pi pi-check-square',
      command: (): void => void this.router.navigate(['/work'], { queryParams: { newTask: '1' } }),
    },
    {
      label: 'Contact',
      icon: 'pi pi-user-plus',
      command: (): void => void this.router.navigate(['/people'], { queryParams: { new: '1' } }),
    },
  ];

  /** Send meeting audio left unsent by an earlier visit (closed tab, crash, network cut). */
  private startChunkSender(): void {
    const injector = inject(Injector);
    setTimeout(() => {
      void import('../meetings/chunk-sender').then(({ ChunkSender }) => {
        injector.get(ChunkSender).start();
      });
    }, CHUNK_SENDER_DELAY_MS);
  }

  /** Install keyboard shortcuts and send the daily telemetry ping when allowed. */
  constructor() {
    inject(ShortcutService).install();
    this.startChunkSender();
    effect(() => {
      if (this.telemetry.consent() === true) {
        void this.telemetry.pingIfDue();
      }
    });
    effect(() => {
      this.url();
      this.moreOpen.set(false);
      this.pageSidebar.setOpen(false);
    });
    effect((onCleanup) => {
      if (this.collapsed()) {
        this.compact.set(true);
        return;
      }
      const timer = setTimeout(() => {
        this.compact.set(false);
      }, RAIL_TRANSITION_MS);
      onCleanup(() => {
        clearTimeout(timer);
      });
    });
  }

  /** Close the menu and the page sidebar (backdrop tap, Escape key). */
  protected closeMenu(): void {
    this.moreOpen.set(false);
    this.pageSidebar.setOpen(false);
  }

  /** Open or close the menu (closes the page sidebar). */
  protected toggleMenu(): void {
    this.pageSidebar.setOpen(false);
    this.moreOpen.update((open) => !open);
  }

  /**
   * Run the page action bubble (closes the menu and the page sidebar).
   *
   * @param action - Action to run.
   */
  protected runPageAction(action: PageAction): void {
    this.closeMenu();
    action.run();
  }

  /** Open or close the page sidebar (closes the menu). */
  protected togglePageSidebar(): void {
    this.moreOpen.set(false);
    this.pageSidebar.toggle();
  }

  /** Collapse or expand the navigation rail. */
  protected toggleRail(): void {
    this.collapsed.update((value) => !value);
  }

  /** Expand the navigation rail at its default width. */
  protected resetRail(): void {
    this.collapsed.set(false);
    this.railWidth.set(RAIL_DEFAULT_WIDTH);
  }
}
