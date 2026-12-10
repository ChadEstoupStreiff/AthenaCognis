/**
 * State of a data source: active (added, on), disabled (added, off), available (set up, not
 * added), inactive (not set up), incoming (planned).
 */
export type DataSourceState = 'active' | 'disabled' | 'available' | 'inactive' | 'incoming';

/** Where a data source lives: an outside service or an AthenaCognis feature. */
export type DataSourceOrigin = 'external' | 'athenacognis';

/** One choice of a multiselect config field. */
export interface DataSourceOption {
  readonly value: string;
  readonly label: string;
}

/** One linked agenda of a "calendars" field, with its own privacy settings. */
export interface AgendaCalendar {
  /** Shown as the calendar of its events; "" keeps the name inside the ICS. */
  readonly name: string;
  /** ICS or webcal link (secret). */
  readonly link: string;
  readonly skip_all_day: boolean;
  /** Share attendees, location and notes with AI. */
  readonly share_people: boolean;
}

/** One setting of a data source, declared by the backend and rendered generically. */
export interface DataSourceField {
  /** Setting key (`activity_<source>_<name>`). */
  readonly key: string;
  readonly label: string;
  readonly hint: string;
  readonly kind: 'multiselect' | 'toggle' | 'text' | 'lines' | 'folders' | 'calendars';
  /** Value when the setting is unset. */
  readonly default: boolean | string | readonly string[] | readonly AgendaCalendar[];
  // Mutable type: PrimeNG multiselect takes `any[]`.
  readonly options: DataSourceOption[];
  /** Multiselect text when nothing is picked. */
  readonly placeholder: string;
  /** Value shown masked once set (secret links). */
  readonly secret: boolean;
}

/** Subfolder listed by a folder picker (`GET /activity/sources/{key}/folders`). */
export interface FolderEntry {
  readonly name: string;
  /** Path relative to the source root. */
  readonly path: string;
  readonly has_children: boolean;
}

/** Progress of the latest feed collect phase (`GET /activity/sources/{key}/progress`). */
export interface ScanProgress {
  readonly running: boolean;
  /** Phase name, e.g. "Reading calendars". */
  readonly desc: string;
  /** Steps done. */
  readonly done: number;
  readonly total: number;
  /** Step name, e.g. "folders". */
  readonly unit: string;
  /** Items found along the way, e.g. files read. */
  readonly items: number;
  /** Item name, "" when items are not counted. */
  readonly item_unit: string;
  /** Seconds spent in the phase. */
  readonly elapsed: number;
}

/** One data source (`GET /activity/sources`). */
export interface DataSourceInfo {
  readonly key: string;
  readonly label: string;
  readonly icon: string;
  readonly description: string;
  readonly origin: DataSourceOrigin;
  readonly state: DataSourceState;
  /** Short status ("2 accounts", "Incoming"). */
  readonly detail: string;
  /** In-app route to set the source up, null when none. */
  readonly setup_link: string | null;
  /** User instruction for the AI summarizing this source. */
  readonly instruction: string;
  /** Settings of the source, without live suggestions (see `GET /activity/sources/{key}/fields`). */
  readonly config: readonly DataSourceField[];
}

/** One normalized activity (`GET /activity/sources/{key}/feed`). */
export interface ActivityItem {
  readonly id: string;
  readonly source: string;
  /** Source-specific kind ("received", "sent", …). */
  readonly kind: string;
  /** ISO datetime, naive UTC. */
  readonly occurred_at: string;
  readonly title: string;
  readonly summary: string;
  readonly actors: readonly string[];
  /** In-app URL of the item, null when none. */
  readonly link: string | null;
  readonly details: Readonly<Record<string, string>>;
  /** One-line text form for AI day summaries. */
  readonly ai_context: string;
}

/** What the user wrote they did on one local day (Manual data source). */
export interface ManualEntry {
  /** Local day, "YYYY-MM-DD". */
  readonly day: string;
  /** ISO datetime, naive UTC: moment of the entry in the feed. */
  readonly occurred_at: string;
  /** Markdown. */
  readonly content: string;
  /** ISO datetime, naive UTC. */
  readonly updated_at: string;
}
