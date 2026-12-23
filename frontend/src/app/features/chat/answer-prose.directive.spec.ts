import { Component, signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { describe, expect, it } from 'vitest';

import { CitationPanelService } from '../../core/citations/citation-panel.service';
import type { Citation } from '../../core/models';
import { AnswerProseDirective } from './answer-prose.directive';

function citation(id: string): Citation {
  return {
    id,
    chunk: `chunk-${id}`,
    path: 'docs/adr/0001-pgvector-over-qdrant.md',
    heading_path: 'ADR 0001 > Decision',
    source_name: 'docs',
    start_line: 1,
    end_line: 9,
    content: 'Use pgvector.',
    highlights: [],
  };
}

@Component({
  imports: [AnswerProseDirective],
  template: `<div
    [lorebaseAnswerProse]="content()"
    [citations]="citations()"
    messageId="m1"
    [streaming]="streaming()"
  ></div>`,
})
class HostComponent {
  readonly content = signal('');
  readonly citations = signal<Citation[]>([]);
  readonly streaming = signal(false);
}

async function render(content: string, citations: Citation[] = [], streaming = false) {
  const fixture = TestBed.createComponent(HostComponent);
  fixture.componentInstance.content.set(content);
  fixture.componentInstance.citations.set(citations);
  fixture.componentInstance.streaming.set(streaming);
  fixture.detectChanges();
  await fixture.whenStable();
  return { fixture, el: fixture.nativeElement as HTMLElement };
}

describe('AnswerProseDirective', () => {
  it('turns each marker into a button named after its source', async () => {
    const { el } = await render('Postgres holds the vectors.[1] No drift.[1][2]', [
      citation('a'),
      citation('b'),
    ]);

    const markers = Array.from(el.querySelectorAll('button.cite-marker'));
    expect(markers.map((marker) => marker.textContent)).toEqual(['1', '1', '2']);
    expect(markers.map((marker) => marker.getAttribute('aria-label'))).toEqual([
      'Source 1',
      'Source 1',
      'Source 2',
    ]);
    expect(markers.every((marker) => marker.getAttribute('aria-expanded') === 'false')).toBe(true);
    // The word and its numbers stay on one line.
    expect(markers[0].closest('.cite-anchor')?.textContent).toBe('vectors.1');
  });

  it('renders an answer saved before markers existed as plain prose', async () => {
    const { el } = await render('An older answer, with a literal [1] in it.');

    expect(el.querySelector('.cite-marker')).toBeNull();
    expect(el.textContent).toContain('a literal [1] in it.');
  });

  it('leaves a number with no citation behind, and code, as text', async () => {
    const { el } = await render('Use `arr[1]` here.[1] Not a source.[3]', [citation('a')]);

    expect(el.querySelectorAll('button.cite-marker')).toHaveLength(1);
    expect(el.querySelector('code')?.textContent).toBe('arr[1]');
    expect(el.textContent).toContain('Not a source.[3]');
  });

  it('draws markers while the answer streams, and hides one still arriving', async () => {
    const { el } = await render('Postgres holds the vectors.[1] It also[', [], true);

    expect(el.querySelector('button.cite-marker')).toBeNull();
    const drawn = el.querySelector('.cite-marker.pending');
    expect(drawn?.textContent).toBe('1');
    expect(drawn?.getAttribute('aria-hidden')).toBe('true');
    expect(el.textContent?.trim().endsWith('It also')).toBe(true);
  });

  it('opens the cited passage from a marker, and closes it from the same one', async () => {
    const citations = [citation('a'), citation('b')];
    const { fixture, el } = await render('One.[1] Two.[2]', citations);
    const panel = TestBed.inject(CitationPanelService);
    const second = el.querySelectorAll<HTMLButtonElement>('button.cite-marker')[1];

    second.click();
    fixture.detectChanges();
    await fixture.whenStable();

    expect(panel.open()).toMatchObject({ messageId: 'm1', number: 2, citation: citations[1] });
    expect(panel.open()?.trigger).toBe(second);
    expect(second.classList.contains('active')).toBe(true);
    expect(second.getAttribute('aria-expanded')).toBe('true');

    second.click();
    fixture.detectChanges();
    await fixture.whenStable();

    expect(panel.open()).toBeNull();
    expect(second.classList.contains('active')).toBe(false);
    expect(second.getAttribute('aria-expanded')).toBe('false');
  });

  it('sanitizes the Markdown before adding its markers', async () => {
    const { el } = await render('Fine.[1] <img src="x" onerror="alert(1)">', [citation('a')]);

    expect(el.querySelector('[onerror]')).toBeNull();
    expect(el.querySelectorAll('button.cite-marker')).toHaveLength(1);
  });
});
