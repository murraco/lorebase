import { TestBed } from '@angular/core/testing';
import { describe, expect, it, vi } from 'vitest';

import { AnalyticsService } from '../../core/analytics/analytics.service';
import type { DashboardMetrics, SystemStatus } from '../../core/models';
import { SystemService } from '../../core/system/system.service';
import { PanelPage } from './panel.page';

const DASHBOARD: DashboardMetrics = {
  documents: 9,
  queries_today: 3,
  queries_by_day: [],
  cost_this_month_usd: 0.0132,
  positive_feedback_percent: null,
  total_feedback: 0,
  latency_p50_ms: 3800,
  latency_p95_ms: 5200,
  never_retrieved_documents: 0,
};

const STATUS = {
  chunks: 1240,
  embedded_chunks: 1236,
  answers: 8,
  ungrounded_answers: 2,
  avg_citations_per_answer: 2.38,
} as SystemStatus;

async function render(status: Promise<SystemStatus>, dashboard = DASHBOARD) {
  TestBed.configureTestingModule({
    imports: [PanelPage],
    providers: [
      { provide: AnalyticsService, useValue: { dashboard: vi.fn().mockResolvedValue(dashboard) } },
      { provide: SystemService, useValue: { status: vi.fn().mockReturnValue(status) } },
    ],
  });
  const fixture = TestBed.createComponent(PanelPage);
  fixture.detectChanges();
  // ngOnInit awaits both requests; a macrotask lets their promises settle.
  await new Promise((resolve) => setTimeout(resolve));
  fixture.detectChanges();
  const el = fixture.nativeElement as HTMLElement;
  const card = (label: string) =>
    Array.from(el.querySelectorAll('.card')).find(
      (c) => c.querySelector('.label')?.textContent?.trim() === label,
    );
  return { el, card };
}

describe('PanelPage', () => {
  it('shows the corpus and answer-quality figures the chat bar used to show', async () => {
    const { card } = await render(Promise.resolve(STATUS));

    expect(card('Chunks')?.querySelector('.num')?.textContent?.trim()).toBe('1,240');
    // 1236 of 1240 is 99.7%: rounded down, it does not read as done.
    expect(card('Chunks')?.querySelector('.sub')?.textContent?.trim()).toBe('99% indexed');
    expect(card('Cites per answer')?.querySelector('.num')?.textContent?.trim()).toBe('2.38');
    const ungrounded = card('Ungrounded');
    expect(ungrounded?.querySelector('.num')?.textContent?.trim()).toBe('25%');
    expect(ungrounded?.querySelector('.sub')?.textContent?.trim()).toBe('2 of 8 answers');
    expect(ungrounded?.classList.contains('warn')).toBe(true);
  });

  it('counts a single answer in the singular', async () => {
    const { card } = await render(
      Promise.resolve({ ...STATUS, answers: 1, ungrounded_answers: 0 } as SystemStatus),
    );

    const ungrounded = card('Ungrounded');
    expect(ungrounded?.querySelector('.sub')?.textContent?.trim()).toBe('0 of 1 answer');
    expect(ungrounded?.classList.contains('warn')).toBe(false);
  });

  it('labels the documents with no cited chunk as never cited', async () => {
    // A document can be retrieved and still never cited, so "Never retrieved" would be wrong.
    const { card } = await render(Promise.resolve(STATUS), {
      ...DASHBOARD,
      never_retrieved_documents: 3,
    });

    const neverCited = card('Never cited');
    expect(neverCited?.querySelector('.num')?.textContent?.trim()).toBe('3');
    expect(neverCited?.classList.contains('warn')).toBe(true);
  });

  it('labels each bar with its own weekday, west of Greenwich too', async () => {
    vi.stubEnv('TZ', 'America/Argentina/Buenos_Aires');
    try {
      expect(new Date(2026, 11, 22).getTimezoneOffset()).toBe(180);
      const { el } = await render(Promise.resolve(STATUS), {
        ...DASHBOARD,
        queries_by_day: [
          { date: '2026-12-21', count: 0 },
          { date: '2026-12-22', count: 1 },
        ],
      });

      expect(Array.from(el.querySelectorAll('.bar-label'), (label) => label.textContent)).toEqual([
        'Mon',
        'Tue',
      ]);
    } finally {
      vi.unstubAllEnvs();
    }
  });

  it('keeps the rest of the panel when the status cannot load', async () => {
    const { el, card } = await render(Promise.reject(new Error('down')));

    expect(card('Documents')).toBeDefined();
    expect(card('Chunks')).toBeUndefined();
    expect(el.querySelector('.state.error')).toBeNull();
  });
});
