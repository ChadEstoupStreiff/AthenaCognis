import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  model,
  resource,
  signal,
} from '@angular/core';
import { DatePipe, DecimalPipe } from '@angular/common';
import { FormsModule } from '@angular/forms';
import type { EChartsCoreOption } from 'echarts/core';
import { ButtonModule } from 'primeng/button';
import { DatePickerModule } from 'primeng/datepicker';
import { DialogModule } from 'primeng/dialog';
import { SelectButtonModule } from 'primeng/selectbutton';
import { TooltipModule } from 'primeng/tooltip';
import { ApiClient, backendUrl } from '../../core/api/api-client';
import { ThemeService } from '../../core/theme/theme.service';
import { ChartComponent } from '../../shared/ui/chart.component';
import { TokenCountComponent } from './token-count.component';
import {
  addCells,
  type AiUsageResponse,
  approxMark,
  type DayCell,
  compactTokens,
  dailySeries,
  featureName,
  OTHER_MODELS,
  periodDays,
  providerName,
  slotColor,
  SLOT_COUNT,
  totalTokens,
  rangePeriod,
  USAGE_RANGES,
  type UsageRange,
} from './token-usage';

const CHART_HEIGHT = 340;
const BAR_MAX_WIDTH = 28;

/** One bar series of the daily chart. */
interface ChartSeries {
  readonly name: string;
  readonly color: string;
  readonly cells: readonly DayCell[];
}

/** Hovered bar of the axis tooltip (ECharts callback shape, fields used). */
interface TooltipItem {
  readonly axisValueLabel: string;
  readonly marker: string;
  readonly seriesName: string;
  readonly data: { readonly value: number; readonly estimatedCalls: number };
}

/**
 * Tooltip of one day: tokens of each provider model, "~" when some were estimated.
 *
 * @param items - Hovered bars of the day.
 * @returns HTML (series names are escaped).
 */
function dayTooltip(items: readonly TooltipItem[]): string {
  const lines = items
    .filter((item) => item.data.value > 0)
    .map(
      (item) =>
        `${item.marker}${escapeHtml(item.seriesName)}: <b>${approxMark(item.data.estimatedCalls)}${compactTokens(item.data.value)}</b> tokens`,
    );
  return [escapeHtml(items[0]?.axisValueLabel ?? ''), ...lines].join('<br>');
}

/**
 * Escape text for HTML.
 *
 * @param text - Text.
 * @returns Escaped text.
 */
function escapeHtml(text: string): string {
  const entities: Record<string, string> = {
    '&': '&amp;',
    '<': '&lt;',
    '>': '&gt;',
    '"': '&quot;',
  };
  return text.replace(/[&<>"]/g, (character) => entities[character] ?? character);
}

/** Full-window report of the tokens each AI provider used. */
@Component({
  selector: 'ac-token-usage-dialog',
  imports: [
    DatePipe,
    DecimalPipe,
    FormsModule,
    ButtonModule,
    DatePickerModule,
    DialogModule,
    SelectButtonModule,
    TooltipModule,
    ChartComponent,
    TokenCountComponent,
  ],
  templateUrl: './token-usage-dialog.component.html',
  styleUrl: './token-usage-dialog.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class TokenUsageDialogComponent {
  private readonly api = inject(ApiClient);
  private readonly theme = inject(ThemeService);

  /** Dialog shown. */
  readonly visible = model(false);

  protected readonly ranges = [...USAGE_RANGES];
  protected readonly today = new Date();
  protected readonly range = signal<UsageRange>('month');
  /** Picked days of the custom range (starts on this month); second null while picking. */
  protected readonly customDays = signal<(Date | null)[]>([
    new Date(this.today.getFullYear(), this.today.getMonth(), 1),
    this.today,
  ]);
  /** Period shown, null while a custom range is incomplete. */
  protected readonly period = computed(() =>
    rangePeriod(this.range(), this.customDays(), new Date()),
  );
  protected readonly providerName = providerName;
  protected readonly featureName = featureName;
  protected readonly totalTokens = totalTokens;
  protected readonly chartHeight = CHART_HEIGHT;

  protected readonly usage = resource({
    params: () => (this.visible() ? (this.period() ?? undefined) : undefined),
    loader: ({ params, abortSignal }) =>
      this.api.get<AiUsageResponse>(backendUrl('/ai/usage'), {
        params: {
          first_day: params.firstDay,
          last_day: params.lastDay,
          // getTimezoneOffset is UTC minus local time.
          utc_offset_minutes: -new Date().getTimezoneOffset(),
        },
        signal: abortSignal,
      }),
  });

  protected readonly report = computed(() => this.usage.value()?.report);
  protected readonly approxMark = approxMark;
  /** First recorded moment, stored as naive UTC. */
  protected readonly trackingSince = computed(() => {
    const since = this.usage.value()?.tracking_since;
    return since ? new Date(`${since}Z`) : null;
  });

  private readonly days = computed(() => {
    const period = this.period();
    return period === null ? [] : periodDays(period);
  });

  private readonly series = computed<ChartSeries[]>(() => {
    const report = this.report();
    const period = this.period();
    if (report === undefined || period === null) {
      return [];
    }
    const dark = this.theme.dark();
    const daily = dailySeries(report.by_day, period);
    const result: ChartSeries[] = daily.slice(0, SLOT_COUNT).map((entry, slot) => ({
      name: `${providerName(entry.provider)} · ${entry.model}`,
      color: slotColor(slot, dark),
      cells: entry.cells,
    }));
    const [first, ...others] = daily.slice(SLOT_COUNT);
    if (first !== undefined) {
      const cells = others.reduce<readonly DayCell[]>(
        (sum, entry) =>
          sum.map((cell, index) => {
            const added = entry.cells[index];
            return added === undefined ? cell : addCells(cell, added);
          }),
        first.cells,
      );
      result.push({ name: OTHER_MODELS, color: slotColor(-1, dark), cells });
    }
    return result;
  });

  protected readonly chart = computed<EChartsCoreOption>(() => ({
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      formatter: (items: readonly TooltipItem[]) => dayTooltip(items),
    },
    legend: { bottom: 0, type: 'scroll' },
    grid: { left: 56, right: 16, top: 16, bottom: 56 },
    xAxis: { type: 'category', data: this.days() },
    yAxis: {
      type: 'value',
      axisLabel: { formatter: (value: number) => compactTokens(value) },
      splitLine: { lineStyle: { opacity: 0.4 } },
    },
    dataZoom: [{ type: 'inside' }],
    series: this.series().map((entry) => ({
      name: entry.name,
      type: 'bar',
      stack: 'tokens',
      barMaxWidth: BAR_MAX_WIDTH,
      data: entry.cells.map((cell) => ({
        value: cell.tokens,
        estimatedCalls: cell.estimatedCalls,
      })),
      itemStyle: { color: entry.color },
    })),
  }));
}
