import { DecimalPipe } from '@angular/common';
import { Component, computed, inject, OnInit, signal } from '@angular/core';

import { AnalyticsService } from '../../core/analytics/analytics.service';
import type { DashboardMetrics, SystemStatus } from '../../core/models';
import { SystemService } from '../../core/system/system.service';

@Component({
  selector: 'lorebase-panel-page',
  imports: [DecimalPipe],
  templateUrl: './panel.page.html',
  styleUrl: './panel.page.css',
})
export class PanelPage implements OnInit {
  private readonly analyticsService = inject(AnalyticsService);
  private readonly systemService = inject(SystemService);

  protected readonly metrics = signal<DashboardMetrics | null>(null);
  /** Corpus and answer-quality figures, from the same endpoint as System
   * status so the two never disagree. Optional: without it the panel still
   * shows the rest. */
  protected readonly status = signal<SystemStatus | null>(null);
  protected readonly loading = signal(true);
  protected readonly error = signal<string | null>(null);

  /** The tallest bar sets the scale for every other bar — without this a
   * quiet 14-day stretch (max 2 queries/day) would draw every bar nearly
   * full height, and a single busy day would make everything else vanish
   * to nothing. */
  protected readonly maxDailyQueries = computed(() => {
    const days = this.metrics()?.queries_by_day ?? [];
    return Math.max(1, ...days.map((d) => d.count));
  });

  async ngOnInit(): Promise<void> {
    const status = this.systemService.status().catch(() => null);
    try {
      this.metrics.set(await this.analyticsService.dashboard());
      this.status.set(await status);
    } catch {
      this.error.set("Couldn't load the dashboard.");
    } finally {
      this.loading.set(false);
    }
  }

  protected barPercent(count: number): number {
    return Math.round((count / this.maxDailyQueries()) * 100);
  }

  protected dayLabel(isoDate: string): string {
    // en-US, always, to match the app's English text and not the visitor's
    // locale. A date-only string parses as midnight UTC, so it is read back
    // in UTC too: in the visitor's zone, west of Greenwich, it is still
    // the day before.
    return new Date(isoDate).toLocaleDateString('en-US', { weekday: 'short', timeZone: 'UTC' });
  }

  // Four decimals, not two: at light usage a month's total is still
  // fractions of a cent, and toFixed(2) prints a misleading "$0.00" for
  // any real, nonzero cost below half a cent (same reasoning as the
  // per-answer cost in chat.page.ts).
  protected formatCost(usd: number | null): string {
    return usd === null ? '—' : `$${usd.toFixed(4)}`;
  }

  protected formatPercent(value: number | null): string {
    return value === null ? '—' : `${value}%`;
  }

  protected formatMs(ms: number | null): string {
    return ms === null ? '—' : `${ms}ms`;
  }

  /** Rounded down: anything under 100 means part of the corpus can't be
   * found by meaning yet, and 99.6% must not read as done. */
  protected indexedPercent(status: SystemStatus): number | null {
    return status.chunks === 0 ? null : Math.floor((status.embedded_chunks / status.chunks) * 100);
  }

  /** Answers that cited nothing: the system prompt forbids answering
   * outside the notes, so any share above zero is worth a look. */
  protected ungroundedPercent(status: SystemStatus): number | null {
    return status.answers === 0
      ? null
      : Math.round((status.ungrounded_answers / status.answers) * 100);
  }
}
