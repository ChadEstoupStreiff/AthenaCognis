import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  input,
  resource,
} from '@angular/core';
import { Router, RouterLink } from '@angular/router';
import { TabsModule } from 'primeng/tabs';
import { DashboardApi } from '../../core/dashboard/dashboard.api';
import { CaptureService } from '../../core/capture/capture.service';
import { SettingsStore } from '../../core/settings/settings.store';
import {
  type DailyText,
  type DailyTextKind,
  type DailyTextLanguage,
  greetingText,
  offlineText,
  onlineText,
  parseDailyTextKind,
  parseDailyTextLanguage,
} from './daily-text';
import { QUICK_ACTIONS } from './home-feed';
import { HomeInsightsComponent } from './home-insights.component';
import { HomeTodayComponent } from './home-today.component';

/** Retry the online text this often while offline sentences are shown. */
const OFFLINE_RETRY_MS = 300_000;
const INSIGHTS_TAB = 'insights';
const TODAY_TAB = 'today';
const DATE_FORMAT = new Intl.DateTimeFormat(undefined, {
  weekday: 'long',
  day: 'numeric',
  month: 'long',
});

/** Home: daily text, quick actions, a Today dashboard and an Insights tab. */
@Component({
  selector: 'ac-home-page',
  imports: [RouterLink, TabsModule, HomeInsightsComponent, HomeTodayComponent],
  templateUrl: './home.page.html',
  styleUrl: './home.page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class HomePage {
  private readonly dashboard = inject(DashboardApi);
  private readonly settings = inject(SettingsStore);
  private readonly router = inject(Router);
  private readonly capture = inject(CaptureService);

  /** Query parameter: active tab. */
  readonly tab = input<string | undefined>(undefined);

  protected readonly activeTab = computed(() =>
    this.tab() === INSIGHTS_TAB ? INSIGHTS_TAB : TODAY_TAB,
  );
  protected readonly quickActions = QUICK_ACTIONS;
  private readonly now = new Date();
  protected readonly todayLabel = DATE_FORMAT.format(this.now);
  private readonly dailyResource = resource({
    params: () =>
      this.settings.get('home_daily_text_enabled')
        ? {
            kind: parseDailyTextKind(this.settings.get('home_daily_text_kind')),
            language: parseDailyTextLanguage(this.settings.get('home_daily_text_language')),
          }
        : undefined,
    loader: ({ params, abortSignal }) => this.loadDaily(params.kind, params.language, abortSignal),
  });
  /** Undefined until the first answer. */
  protected readonly daily = computed(() => this.dailyResource.value());

  constructor() {
    effect((onCleanup) => {
      if (this.daily()?.offline !== true) {
        return;
      }
      const retry = (): void => {
        this.dailyResource.reload();
      };
      const timer = setInterval(retry, OFFLINE_RETRY_MS);
      window.addEventListener('online', retry);
      onCleanup(() => {
        clearInterval(timer);
        window.removeEventListener('online', retry);
      });
    });
  }

  /**
   * Text of the day: greeting locally, else online, else an offline sentence.
   *
   * @param kind - Kind of text.
   * @param language - Language.
   * @param signal - Abort signal.
   * @returns Text to show.
   */
  private async loadDaily(
    kind: DailyTextKind,
    language: DailyTextLanguage,
    signal: AbortSignal,
  ): Promise<DailyText> {
    if (kind === 'greeting') {
      return greetingText(language, this.now);
    }
    try {
      return onlineText(kind, language, await this.dashboard.dailyText(kind, language, signal));
    } catch (error: unknown) {
      if (signal.aborted) {
        throw error;
      }
      return offlineText(kind, language, this.now);
    }
  }

  /** Open the voice memo recorder. */
  protected recordVoice(): void {
    this.capture.openVoice();
  }

  /**
   * Switch tab.
   *
   * @param tab - Tab value.
   */
  protected selectTab(tab: string | number | undefined): void {
    void this.router.navigate([], {
      queryParams: { tab: tab === INSIGHTS_TAB ? INSIGHTS_TAB : null },
      replaceUrl: true,
    });
  }
}
