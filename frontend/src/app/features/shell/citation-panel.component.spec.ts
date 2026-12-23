import { Component } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter, Router } from '@angular/router';
import { afterEach, describe, expect, it } from 'vitest';

import { CitationPanelService } from '../../core/citations/citation-panel.service';
import type { Citation } from '../../core/models';
import { CitationPanelComponent } from './citation-panel.component';

@Component({ template: '' })
class ElsewhereComponent {}

const CONTENT = '## Decision\n\nUse `pgvector` as a PostgreSQL extension. Nothing to keep in sync.';

const CITATION: Citation = {
  id: 'c2',
  chunk: 'chunk-2',
  path: 'docs/adr/0001-pgvector-over-qdrant.md',
  heading_path: 'ADR 0001 > Decision',
  source_name: 'docs',
  start_line: 17,
  end_line: 25,
  content: CONTENT,
  highlights: [[CONTENT.indexOf('Use'), CONTENT.indexOf(' Nothing')]],
};

async function setup({ sheet }: { sheet: boolean }) {
  TestBed.configureTestingModule({
    imports: [CitationPanelComponent],
    providers: [provideRouter([{ path: 'elsewhere', component: ElsewhereComponent }])],
  });
  const panel = TestBed.inject(CitationPanelService);
  panel.sheet.set(sheet);
  const fixture = TestBed.createComponent(CitationPanelComponent);
  fixture.detectChanges();

  // The marker that opens it lives in the answer, outside the panel.
  const trigger = document.createElement('button');
  trigger.textContent = '2';
  document.body.append(trigger);
  trigger.focus();

  panel.open.set({ messageId: 'm1', number: 2, citation: CITATION, trigger });
  fixture.detectChanges();
  await fixture.whenStable();
  return { fixture, panel, trigger, el: fixture.nativeElement as HTMLElement };
}

function key(name: string, options: KeyboardEventInit = {}): KeyboardEvent {
  const event = new KeyboardEvent('keydown', {
    key: name,
    bubbles: true,
    cancelable: true,
    ...options,
  });
  document.dispatchEvent(event);
  return event;
}

afterEach(() => {
  document.body.querySelectorAll('body > button').forEach((button) => button.remove());
});

describe('CitationPanelComponent', () => {
  it('shows the passage beside the answer, its supporting sentence marked', async () => {
    const { el } = await setup({ sheet: false });

    const aside = el.querySelector('aside.cite-panel')!;
    expect(aside.getAttribute('role')).toBeNull();
    expect(aside.getAttribute('aria-label')).toBe('Cited passage');
    expect(el.querySelector('.cite-scrim')).toBeNull();
    expect(el.querySelector('.cite-n')?.textContent).toBe('2');
    expect(el.querySelector('.cite-title')?.textContent).toBe('ADR 0001 › Decision');
    expect(el.querySelector('.cite-doc')?.textContent).toContain('0001-pgvector-over-qdrant.md');
    expect(el.querySelector('.cite-doc')?.textContent).toContain('lines 17–25');
    expect(el.querySelector('.cite-body mark')?.textContent).toBe(
      'Use pgvector as a PostgreSQL extension.',
    );
    // Its own heading is the title, not part of the body.
    expect(el.querySelector('.cite-body h2')).toBeNull();
  });

  it('moves focus to the passage title when it opens', async () => {
    const { el } = await setup({ sheet: false });

    expect(document.activeElement).toBe(el.querySelector('.cite-title'));
  });

  it('closes on Escape and gives focus back to the marker that opened it', async () => {
    const { fixture, panel, trigger, el } = await setup({ sheet: false });

    expect(key('Escape').defaultPrevented).toBe(true);
    fixture.detectChanges();

    expect(panel.open()).toBeNull();
    expect(el.querySelector('aside')).toBeNull();
    expect(document.activeElement).toBe(trigger);
  });

  it('leaves Escape to another dialog open on top of it', async () => {
    const { panel } = await setup({ sheet: false });
    const dialog = document.createElement('div');
    dialog.setAttribute('aria-modal', 'true');
    document.body.append(dialog);

    key('Escape');

    expect(panel.open()).not.toBeNull();
    dialog.remove();
  });

  it('opens as a modal sheet over a scrim on a narrow screen', async () => {
    const { fixture, panel, el } = await setup({ sheet: true });

    const aside = el.querySelector('aside.cite-panel')!;
    expect(aside.classList.contains('sheet')).toBe(true);
    expect(aside.getAttribute('role')).toBe('dialog');
    expect(aside.getAttribute('aria-modal')).toBe('true');
    expect(el.querySelector('.cite-grip')).not.toBeNull();

    (el.querySelector('.cite-scrim') as HTMLButtonElement).click();
    fixture.detectChanges();

    expect(panel.open()).toBeNull();
  });

  it('keeps Tab inside the sheet', async () => {
    const { el } = await setup({ sheet: true });
    const close = el.querySelector<HTMLElement>('.cite-close')!;
    const body = el.querySelector<HTMLElement>('.cite-body')!;

    body.focus();
    expect(key('Tab').defaultPrevented).toBe(true);
    expect(document.activeElement).toBe(close);

    expect(key('Tab', { shiftKey: true }).defaultPrevented).toBe(true);
    expect(document.activeElement).toBe(body);
  });

  it('closes the sheet when it is pulled down far enough', async () => {
    const { fixture, panel, el } = await setup({ sheet: true });
    const handle = el.querySelector('.cite-handle')!;
    const pointer = (type: string, clientY: number) =>
      handle.dispatchEvent(new MouseEvent(type, { clientY, button: 0, bubbles: true }));

    pointer('pointerdown', 400);
    pointer('pointermove', 440);
    pointer('pointerup', 440);
    fixture.detectChanges();
    expect(panel.open()).not.toBeNull();

    pointer('pointerdown', 400);
    pointer('pointermove', 520);
    fixture.detectChanges();
    expect((el.querySelector('aside') as HTMLElement).style.transform).toBe('translateY(120px)');
    pointer('pointerup', 520);
    fixture.detectChanges();

    expect(panel.open()).toBeNull();
  });

  it('closes when the reader goes to another page', async () => {
    const { fixture, panel } = await setup({ sheet: false });

    await TestBed.inject(Router).navigateByUrl('/elsewhere');
    fixture.detectChanges();

    expect(panel.open()).toBeNull();
  });
});
