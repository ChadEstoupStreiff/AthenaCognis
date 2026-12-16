import { inject, Injectable, resource } from '@angular/core';
import { guardSettingValue, type SettingValue } from '@domain/contracts';
import { ApiClient, backendUrl } from '../api/api-client';
import { DataSync } from '../state/data-sync.service';
import { latestValue } from '../state/latest-value';

/** Settings read by several pages, with their types. */
interface KnownSettings {
  readonly search_default_timeframe_days: number;
  readonly semantic_similarity_threshold: number;
  readonly auto_display_file_size_limit: number;
  readonly target_hourly_working_time: number;
  readonly explorer_default_representation_mode: number;
  readonly projects_default_representation_mode: number;
  readonly enable_auto_preview: boolean;
  readonly research_subject: string;
  readonly research_default_scope: string;
  readonly research_default_period: string;
  readonly mail_auto_preview: boolean;
  readonly mail_auto_download_images: boolean;
  readonly mail_auto_fetch: boolean;
  readonly mail_nav_badge: boolean;
  readonly mail_pinned_first: boolean;
  readonly mail_thread_newest_first: boolean;
  readonly mail_collapse_signature: boolean;
  readonly mail_activity_reset_time: string;
  readonly work_max_visible_columns: number;
  readonly home_daily_text_enabled: boolean;
  readonly home_daily_text_kind: string;
  readonly home_daily_text_language: string;
  readonly notes_default_layout: string;
}

/** Defaults (mirror `back/src/views/settings.py`). */
export const SETTING_DEFAULTS: KnownSettings = {
  search_default_timeframe_days: 30,
  semantic_similarity_threshold: 0.4,
  auto_display_file_size_limit: 10,
  target_hourly_working_time: 7.5,
  explorer_default_representation_mode: 1,
  projects_default_representation_mode: 1,
  enable_auto_preview: true,
  research_subject: '',
  research_default_scope: 'library',
  research_default_period: '1',
  mail_auto_preview: true,
  mail_auto_download_images: false,
  mail_auto_fetch: true,
  mail_nav_badge: true,
  mail_pinned_first: true,
  mail_thread_newest_first: true,
  mail_collapse_signature: false,
  mail_activity_reset_time: '04:00',
  work_max_visible_columns: 6,
  home_daily_text_enabled: true,
  home_daily_text_kind: 'quote',
  home_daily_text_language: 'en',
  notes_default_layout: 'rich',
};

/** Keys with typed defaults. */
export type KnownSettingKey = keyof KnownSettings;

/** Application settings (shared with the Streamlit front: same keys, same encoding). */
@Injectable({ providedIn: 'root' })
export class SettingsStore {
  private readonly api = inject(ApiClient);
  private readonly sync = inject(DataSync);

  /** Every setting (stored values merged over backend defaults). */
  readonly snapshot = resource({
    params: () => this.sync.version('settings')(),
    loader: ({ abortSignal }) =>
      this.api.get<Record<string, SettingValue>>(backendUrl('/settings'), { signal: abortSignal }),
  });

  /** Raw values (empty before the first load, previous ones while reloading). */
  readonly values = latestValue<Readonly<Record<string, SettingValue>>>(this.snapshot, {});

  /**
   * Typed value of a known setting.
   *
   * @param key - Setting key.
   * @returns Stored value, or the default when unset or of the wrong type.
   */
  get<K extends KnownSettingKey>(key: K): KnownSettings[K] {
    const fallback = SETTING_DEFAULTS[key];
    const value = this.values()[key];
    return typeof value === typeof fallback ? (value as KnownSettings[K]) : fallback;
  }

  /**
   * String list setting.
   *
   * @param key - Setting key.
   * @returns Strings of the setting (empty when unset or not a list).
   */
  list(key: string): readonly string[] {
    const value = this.values()[key];
    return Array.isArray(value)
      ? value.filter((item): item is string => typeof item === 'string')
      : [];
  }

  /**
   * Store a setting and refresh the snapshot.
   *
   * @param key - Setting key.
   * @param value - New value.
   */
  async set(key: string, value: SettingValue): Promise<void> {
    await this.api.post(backendUrl(`/settings/${encodeURIComponent(key)}`), {
      value: guardSettingValue(value),
    });
    this.sync.invalidate('settings');
  }
}
