import { TestBed } from '@angular/core/testing';
import { describe, expect, it, vi } from 'vitest';

import { AnalyticsService } from '../../core/analytics/analytics.service';
import type { DashboardMetrics, SystemStatus } from '../../core/models';
import { SystemService } from '../../core/system/system.service';
import { PanelPage } from './panel.page';

const DAYS = Array.from({ length: 14 }, (_, i) => ({
  date: `2026-12-${String(9 + i).padStart(2, '0')}`,
  count: i % 3,
}));

const DASHBOARD: DashboardMetrics = {
  documents: 7,
  queries_today: 1,
  queries_by_day: DAYS,
  cost_this_month_usd: null,
  positive_feedback_percent: null,
  total_feedback: 0,
  latency_p50_ms: null,
  latency_p95_ms: null,
  never_retrieved_documents: 0,
};

const STATUS = {
  chunks: 21,
  embedded_chunks: 21,
  answers: 1,
  ungrounded_answers: 0,
  avg_citations_per_answer: 3,
} as SystemStatus;

describe('PanelPage chart', () => {
  it('lets each day column shrink below its label', async () => {
    // With the default min-width the day names set the column widths, and 14 columns
    // overflow the chart on a phone. The test environment has no layout, so this checks
    // the rule that prevents it.
    TestBed.configureTestingModule({
      imports: [PanelPage],
      providers: [
        {
          provide: AnalyticsService,
          useValue: { dashboard: vi.fn().mockResolvedValue(DASHBOARD) },
        },
        { provide: SystemService, useValue: { status: vi.fn().mockResolvedValue(STATUS) } },
      ],
    });
    const fixture = TestBed.createComponent(PanelPage);
    fixture.detectChanges();
    await new Promise((resolve) => setTimeout(resolve));
    fixture.detectChanges();

    const columns = (fixture.nativeElement as HTMLElement).querySelectorAll<HTMLElement>(
      '.bar-col',
    );
    expect(columns).toHaveLength(14);
    for (const column of columns) {
      expect(['0', '0px']).toContain(getComputedStyle(column).minWidth);
    }
  });
});
