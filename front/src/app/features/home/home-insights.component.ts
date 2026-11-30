import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  resource,
  signal,
} from '@angular/core';
import { ButtonModule } from 'primeng/button';
import { MeterGroupModule } from 'primeng/metergroup';
import { TooltipModule } from 'primeng/tooltip';
import { CatalogStore } from '../../core/catalog/catalog.store';
import { DashboardApi } from '../../core/dashboard/dashboard.api';
import { formatBytes } from '../../shared/pipes/bytes.pipe';
import {
  diskSegments,
  kpiGroups,
  mailCategorySegments,
  topSegments,
  typeColor,
  type MeterSegment,
} from './home-model';

/** Distribution chart of the Insights tab. */
interface InsightChart {
  readonly title: string;
  readonly data: MeterSegment[];
  readonly unit: string;
}

/** Insights tab of Home: counters, storage and distributions. */
@Component({
  selector: 'ac-home-insights',
  imports: [ButtonModule, MeterGroupModule, TooltipModule],
  templateUrl: './home-insights.component.html',
  styleUrl: './home-insights.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class HomeInsightsComponent {
  private readonly dashboard = inject(DashboardApi);
  private readonly catalog = inject(CatalogStore);

  protected readonly refresh = signal(false);
  protected readonly metrics = resource({
    params: () => ({ refresh: this.refresh() }),
    loader: ({ params }) => this.dashboard.metrics(params.refresh),
  });

  protected readonly groups = computed(() => {
    const metrics = this.metrics.value();
    return metrics === undefined ? [] : kpiGroups(metrics);
  });
  protected readonly disk = computed(() => {
    const metrics = this.metrics.value();
    return metrics === undefined ? [] : diskSegments(metrics);
  });
  protected readonly diskTotal = computed(() => this.metrics.value()?.disk.total ?? 0);
  protected readonly diskFree = computed(() => this.metrics.value()?.disk.available ?? 0);
  protected readonly charts = computed<readonly InsightChart[]>(() => {
    const metrics = this.metrics.value();
    if (metrics === undefined) {
      return [];
    }
    const projectColor = (name: string): string => this.catalog.projectColor(name);
    const tagColor = (name: string): string => this.catalog.tagColor(name);
    return [
      {
        title: 'Hours per project',
        data: topSegments(metrics.hoursPerProject, projectColor),
        unit: 'h',
      },
      { title: 'Files by type', data: topSegments(metrics.fileTypes, typeColor), unit: '' },
      {
        title: 'Files per project',
        data: topSegments(metrics.filesPerProject, projectColor),
        unit: '',
      },
      { title: 'Files per tag', data: topSegments(metrics.filesPerTag, tagColor), unit: '' },
      {
        title: 'Received mail by category',
        data: mailCategorySegments(metrics.mailCategories),
        unit: '',
      },
    ];
  });

  /**
   * Total of meter segments.
   *
   * @param segments - Segments.
   * @returns Sum.
   */
  protected total(segments: readonly { value: number }[]): number {
    return segments.reduce((sum, segment) => sum + segment.value, 0);
  }

  /**
   * Format a chart value (hours keep one decimal).
   *
   * @param value - Value.
   * @param unit - Unit suffix ('h' for hours, '' for counts).
   * @returns Label.
   */
  protected amount(value: number, unit: string): string {
    return unit === 'h' ? `${value.toFixed(1)}h` : String(value);
  }

  /**
   * Format bytes.
   *
   * @param bytes - Byte count.
   * @returns Label.
   */
  protected bytes(bytes: number): string {
    return formatBytes(bytes);
  }
}
