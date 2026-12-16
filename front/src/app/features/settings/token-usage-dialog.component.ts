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
import { TabsModule } from 'primeng/tabs';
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
  costLabel,
  dailySeries,
  featureName,
  formatCo2,
  formatCost,
  formatEnergy,
  formatWater,
  OTHER_MODELS,
  periodDays,
  providerName,
  slotColor,
  SLOT_COUNT,
  tokenMetric,
  totalTokens,
  rangePeriod,
  type UsageMetric,
  USAGE_RANGES,
  type UsageRange,
} from './token-usage';

const CHART_HEIGHT = 340;
const BAR_MAX_WIDTH = 28;

/** Tabs of the dialog. */
export type UsageTab = 'usage' | 'cost' | 'impact';

/** What the daily chart of a tab shows. */
interface TabChart {
  readonly metric: UsageMetric;
  /** Axis label of a value. */
  readonly axis: (value: number) => string;
  /** Tooltip text of a value. */
  readonly tooltip: (value: number) => string;
  /** Prefix "~" on values holding estimated token counts. */
  readonly approximate: boolean;
}

const TAB_CHARTS: Record<UsageTab, TabChart> = {
  usage: {
    metric: tokenMetric,
    axis: compactTokens,
    tooltip: (value) => `${compactTokens(value)} tokens`,
    approximate: true,
  },
  cost: {
    metric: (entry) => entry.estimate.cost_usd,
    axis: formatCost,
    tooltip: formatCost,
    approximate: false,
  },
  impact: {
    metric: (entry) => entry.estimate.energy_wh,
    axis: formatEnergy,
    tooltip: formatEnergy,
    approximate: false,
  },
};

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
 * Tooltip of one day: value of each provider model, "~" when some tokens were estimated.
 *
 * @param items - Hovered bars of the day.
 * @param chart - What the chart shows.
 * @returns HTML (series names are escaped).
 */
function dayTooltip(items: readonly TooltipItem[], chart: TabChart): string {
  const lines = items
    .filter((item) => item.data.value > 0)
    .map((item) => {
      const mark = chart.approximate ? approxMark(item.data.estimatedCalls) : '';
      return `${item.marker}${escapeHtml(item.seriesName)}: <b>${mark}${chart.tooltip(item.data.value)}</b>`;
    });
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
    TabsModule,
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
  protected readonly tab = signal<UsageTab>('usage');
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
  protected readonly costLabel = costLabel;
  protected readonly formatCost = formatCost;
  protected readonly formatEnergy = formatEnergy;
  protected readonly formatCo2 = formatCo2;
  protected readonly formatWater = formatWater;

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
    const daily = dailySeries(report.by_day, period, TAB_CHARTS[this.tab()].metric);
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

  /**
   * Switch tab.
   *
   * @param value - Tab value from the tab list.
   */
  protected selectTab(value: string | number | undefined): void {
    if (value === 'usage' || value === 'cost' || value === 'impact') {
      this.tab.set(value);
    }
  }

  protected readonly chart = computed<EChartsCoreOption>(() =>
    this.chartOptions(TAB_CHARTS[this.tab()]),
  );

  /**
   * Options of the daily chart.
   *
   * @param chart - What the chart shows.
   * @returns ECharts options.
   */
  private chartOptions(chart: TabChart): EChartsCoreOption {
    return {
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'shadow' },
        formatter: (items: readonly TooltipItem[]) => dayTooltip(items, chart),
      },
      legend: { bottom: 0, type: 'scroll' },
      grid: { left: 56, right: 16, top: 16, bottom: 56 },
      xAxis: { type: 'category', data: this.days() },
      yAxis: {
        type: 'value',
        axisLabel: { formatter: (value: number) => chart.axis(value) },
        splitLine: { lineStyle: { opacity: 0.4 } },
      },
      dataZoom: [{ type: 'inside' }],
      series: this.series().map((entry) => ({
        name: entry.name,
        type: 'bar',
        stack: 'day',
        barMaxWidth: BAR_MAX_WIDTH,
        data: entry.cells.map((cell) => ({
          value: cell.value,
          estimatedCalls: cell.estimatedCalls,
        })),
        itemStyle: { color: entry.color },
      })),
    };
  }
}
