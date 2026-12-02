import { addDays, formatLocalDate, parseLocalDate } from '@domain/time';
import { AI_TASKS, TEXT_PROVIDERS } from './ai-routing';

/** Token totals of a group of requests (backend shape). */
export interface UsageTotals {
  readonly input_tokens: number;
  readonly output_tokens: number;
  readonly calls: number;
  readonly estimated_calls: number;
}

/** Totals of one provider model. */
export interface ModelUsage {
  readonly provider: string;
  readonly model: string;
  readonly totals: UsageTotals;
}

/** Totals of one feature (AI routing setting prefix). */
export interface FeatureUsage {
  readonly feature: string;
  readonly totals: UsageTotals;
}

/** Totals of one provider on one local day. */
export interface DayUsage {
  readonly day: string;
  readonly provider: string;
  readonly totals: UsageTotals;
}

/** Response of `GET /ai/usage`. */
export interface AiUsageResponse {
  /** Naive UTC moment of the first recorded request, null when none. */
  readonly tracking_since: string | null;
  readonly report: {
    readonly totals: UsageTotals;
    readonly by_model: readonly ModelUsage[];
    readonly by_feature: readonly FeatureUsage[];
    readonly by_day: readonly DayUsage[];
  };
}

/** Period presets of the usage dialog. */
export type UsagePreset = 'today' | 'week' | 'month' | 'days30' | 'year';

/** Period choices: a preset or days picked by hand. */
export type UsageRange = UsagePreset | 'custom';

export const USAGE_RANGES: readonly { readonly value: UsageRange; readonly label: string }[] = [
  { value: 'today', label: 'Today' },
  { value: 'week', label: 'Last 7 days' },
  { value: 'month', label: 'This month' },
  { value: 'days30', label: 'Last 30 days' },
  { value: 'year', label: 'Last 12 months' },
  { value: 'custom', label: 'Custom' },
];

const WEEK_DAYS = 6;
const THIRTY_DAYS = 29;
const YEAR_DAYS = 364;
const THOUSAND = 1_000;
const MILLION = 1_000_000;
const COMPACT_DECIMALS = 1;
const PERCENT = 100;

/** Local period, both days included ("YYYY-MM-DD"). */
export interface UsagePeriod {
  readonly firstDay: string;
  readonly lastDay: string;
}

/**
 * Period of a preset, ending today.
 *
 * @param preset - Preset.
 * @param today - Today.
 * @returns Period.
 */
export function presetPeriod(preset: UsagePreset, today: Date): UsagePeriod {
  const lastDay = formatLocalDate(today);
  const back: Record<Exclude<UsagePreset, 'month'>, number> = {
    today: 0,
    week: WEEK_DAYS,
    days30: THIRTY_DAYS,
    year: YEAR_DAYS,
  };
  if (preset === 'month') {
    return {
      firstDay: formatLocalDate(new Date(today.getFullYear(), today.getMonth(), 1)),
      lastDay,
    };
  }
  return { firstDay: formatLocalDate(addDays(today, -back[preset])), lastDay };
}

/**
 * Period of days picked in a range date picker.
 *
 * @param days - Picked days; the second is null while picking.
 * @returns Period, null until both days are picked.
 */
export function customPeriod(days: readonly (Date | null)[]): UsagePeriod | null {
  const [first, last] = days;
  if (!first || !last) {
    return null;
  }
  const [start, end] = first <= last ? [first, last] : [last, first];
  return { firstDay: formatLocalDate(start), lastDay: formatLocalDate(end) };
}

/**
 * Period of a range choice.
 *
 * @param range - Preset or custom.
 * @param customDays - Days picked for the custom range.
 * @param today - Today.
 * @returns Period, null while the custom range is incomplete.
 */
export function rangePeriod(
  range: UsageRange,
  customDays: readonly (Date | null)[],
  today: Date,
): UsagePeriod | null {
  return range === 'custom' ? customPeriod(customDays) : presetPeriod(range, today);
}

/**
 * Every local day of a period, oldest first.
 *
 * @param period - Period.
 * @returns Days ("YYYY-MM-DD").
 */
export function periodDays(period: UsagePeriod): string[] {
  const first = parseLocalDate(period.firstDay);
  const last = parseLocalDate(period.lastDay);
  if (first === null || last === null) {
    return [];
  }
  const days: string[] = [];
  for (let day = first; day <= last; day = addDays(day, 1)) {
    days.push(formatLocalDate(day));
  }
  return days;
}

/**
 * Display name of a stored provider value (custom providers are stored by name).
 *
 * @param provider - Stored provider.
 * @returns Label.
 */
export function providerName(provider: string): string {
  return TEXT_PROVIDERS.find((option) => option.value === provider)?.label ?? provider;
}

/**
 * Display name of a feature (AI routing setting prefix).
 *
 * @param feature - Setting prefix.
 * @returns Label.
 */
export function featureName(feature: string): string {
  return AI_TASKS.find((task) => task.key === feature)?.label ?? feature;
}

/**
 * Input plus output tokens.
 *
 * @param totals - Totals.
 * @returns Token total.
 */
export function totalTokens(totals: UsageTotals): number {
  return totals.input_tokens + totals.output_tokens;
}

/**
 * Short token count: 950, 12.3k, 4.1M.
 *
 * @param tokens - Count.
 * @returns Text.
 */
export function compactTokens(tokens: number): string {
  if (tokens >= MILLION) {
    return `${(tokens / MILLION).toFixed(COMPACT_DECIMALS)}M`;
  }
  if (tokens >= THOUSAND) {
    return `${(tokens / THOUSAND).toFixed(COMPACT_DECIMALS)}k`;
  }
  return String(tokens);
}

/** Totals of one provider (all its models). */
export interface ProviderUsage {
  readonly provider: string;
  readonly models: number;
  readonly totals: UsageTotals;
}

/**
 * Add two totals.
 *
 * @param left - Totals.
 * @param right - Totals.
 * @returns Sum.
 */
function addTotals(left: UsageTotals, right: UsageTotals): UsageTotals {
  return {
    input_tokens: left.input_tokens + right.input_tokens,
    output_tokens: left.output_tokens + right.output_tokens,
    calls: left.calls + right.calls,
    estimated_calls: left.estimated_calls + right.estimated_calls,
  };
}

/**
 * Total the model rows per provider, most tokens first.
 *
 * @param byModel - Totals per model.
 * @returns Totals per provider.
 */
export function usageByProvider(byModel: readonly ModelUsage[]): ProviderUsage[] {
  const providers = new Map<string, ProviderUsage>();
  for (const row of byModel) {
    const current = providers.get(row.provider);
    providers.set(row.provider, {
      provider: row.provider,
      models: (current?.models ?? 0) + 1,
      totals: current === undefined ? row.totals : addTotals(current.totals, row.totals),
    });
  }
  return [...providers.values()].sort(
    (left, right) => totalTokens(right.totals) - totalTokens(left.totals),
  );
}

/**
 * Share of a part in a whole, in percent with one decimal.
 *
 * @param part - Part.
 * @param whole - Whole.
 * @returns Percent text.
 */
export function sharePercent(part: number, whole: number): string {
  return whole === 0 ? '0%' : `${((part / whole) * PERCENT).toFixed(COMPACT_DECIMALS)}%`;
}

/** Tokens of one provider on one day. */
export interface DayCell {
  readonly tokens: number;
  /** Requests of the day whose tokens were estimated locally. */
  readonly estimatedCalls: number;
}

const EMPTY_CELL: DayCell = { tokens: 0, estimatedCalls: 0 };

/** Tokens per day of each provider, aligned on the period days. */
export interface DailySeries {
  readonly days: readonly string[];
  /** Provider -> cell per day (same order as `days`). */
  readonly providers: ReadonlyMap<string, readonly DayCell[]>;
}

/**
 * Add two day cells.
 *
 * @param left - Cell.
 * @param right - Cell.
 * @returns Sum.
 */
export function addCells(left: DayCell, right: DayCell): DayCell {
  return {
    tokens: left.tokens + right.tokens,
    estimatedCalls: left.estimatedCalls + right.estimatedCalls,
  };
}

/**
 * Spread the per-day totals over every day of the period (missing days are empty).
 *
 * @param byDay - Totals per day and provider.
 * @param period - Period.
 * @returns Series.
 */
export function dailySeries(byDay: readonly DayUsage[], period: UsagePeriod): DailySeries {
  const days = periodDays(period);
  const index = new Map(days.map((day, position) => [day, position]));
  const providers = new Map<string, DayCell[]>();
  for (const entry of byDay) {
    const position = index.get(entry.day);
    if (position === undefined) {
      continue;
    }
    const cells = providers.get(entry.provider) ?? days.map(() => EMPTY_CELL);
    const cell = {
      tokens: totalTokens(entry.totals),
      estimatedCalls: entry.totals.estimated_calls,
    };
    cells[position] = addCells(cells[position] ?? EMPTY_CELL, cell);
    providers.set(entry.provider, cells);
  }
  return { days, providers };
}

/**
 * Prefix of a count holding estimated requests.
 *
 * @param estimatedCalls - Estimated requests in the count.
 * @returns "~" when some were estimated, else empty.
 */
export function approxMark(estimatedCalls: number): string {
  return estimatedCalls > 0 ? '~' : '';
}

/** Categorical slots (light, dark), validated palette, assigned in fixed order. */
const SERIES_COLORS: readonly (readonly [string, string])[] = [
  ['#257de0', '#338ced'],
  ['#f47230', '#e76624'],
  ['#00b894', '#00a888'],
  ['#f2a600', '#d28e05'],
  ['#ee7fac', '#e24d8b'],
  ['#008a17', '#0aac23'],
  ['#6a4ce2', '#9887ef'],
  ['#ec4647', '#eb6263'],
];
/** Gray of the series folded into "Other providers" (light, dark). */
const OTHER_COLOR: readonly [string, string] = ['#8a8a8a', '#9c9c9c'];
export const OTHER_PROVIDERS = 'Other providers';
/** Last slot: built-ins take the first ones, then custom providers by name. */
const SLOT_COUNT = SERIES_COLORS.length;

/**
 * Fixed color slot of each provider: built-ins keep their slot whatever the period;
 * custom providers fill the free slots by name, the rest share the "Other" gray.
 *
 * @param providers - Stored provider values present.
 * @returns Provider -> slot index, -1 for "Other".
 */
export function providerSlots(providers: readonly string[]): ReadonlyMap<string, number> {
  const slots = new Map<string, number>();
  const builtIns = TEXT_PROVIDERS.map((option) => option.value);
  builtIns.forEach((value, slot) => {
    if (providers.includes(value)) {
      slots.set(value, slot);
    }
  });
  const custom = providers.filter((provider) => !builtIns.includes(provider)).sort();
  custom.forEach((provider, rank) => {
    const slot = builtIns.length + rank;
    slots.set(provider, slot < SLOT_COUNT ? slot : -1);
  });
  return slots;
}

/**
 * Color of a slot.
 *
 * @param slot - Slot index, -1 for "Other".
 * @param dark - Dark theme.
 * @returns Hex color.
 */
export function slotColor(slot: number, dark: boolean): string {
  const pair = SERIES_COLORS[slot] ?? OTHER_COLOR;
  return dark ? pair[1] : pair[0];
}
