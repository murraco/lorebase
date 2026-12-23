import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { AuthService } from '../../core/auth/auth.service';
import { CitationPanelService } from '../../core/citations/citation-panel.service';
import { ConversationsService } from '../../core/conversations/conversations.service';
import type { Citation } from '../../core/models';
import { SourcesService } from '../../core/sources/sources.service';
import { ThemeService } from '../../core/theme/theme.service';
import { ShellComponent } from './shell.component';

const CITATION: Citation = {
  id: 'c1',
  chunk: 'chunk-1',
  path: 'docs/adr/0001-pgvector-over-qdrant.md',
  heading_path: 'ADR 0001 > Decision',
  source_name: 'docs',
  start_line: 17,
  end_line: 25,
  content: 'Use pgvector.',
  highlights: [],
};

afterEach(() => {
  vi.unstubAllGlobals();
});

async function setup() {
  // jsdom has no matchMedia; a wide screen, as on a computer.
  vi.stubGlobal('matchMedia', (media: string) => ({
    matches: false,
    media,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }));
  TestBed.configureTestingModule({
    imports: [ShellComponent],
    providers: [
      provideRouter([]),
      {
        provide: AuthService,
        useValue: { currentUser: signal({ username: 'demo', workspaces: [] }), logout: vi.fn() },
      },
      {
        provide: SourcesService,
        useValue: { sources: signal([]), refresh: vi.fn().mockResolvedValue(undefined) },
      },
      {
        provide: ConversationsService,
        useValue: { conversations: signal([]), refresh: vi.fn().mockResolvedValue(undefined) },
      },
      { provide: ThemeService, useValue: { preference: signal('light'), toggle: vi.fn() } },
    ],
  });
  const fixture = TestBed.createComponent(ShellComponent);
  fixture.detectChanges();
  await fixture.whenStable();
  return { fixture, el: fixture.nativeElement as HTMLElement };
}

describe('ShellComponent', () => {
  it('has no metrics bar above the page', async () => {
    const { fixture, el } = await setup();

    expect(el.querySelector('lorebase-metrics-bar')).toBeNull();
    expect(Array.from(el.querySelector('.main')!.children, (child) => child.tagName)).toEqual([
      'ROUTER-OUTLET',
    ]);
    fixture.destroy();
  });

  it('gives an open passage a column of its own on a wide screen only', async () => {
    const { fixture, el } = await setup();
    const panel = TestBed.inject(CitationPanelService);
    const app = el.querySelector('.app')!;
    expect(app.classList.contains('has-cite-panel')).toBe(false);

    panel.open.set({ messageId: 'm1', number: 1, citation: CITATION, trigger: null });
    fixture.detectChanges();
    await fixture.whenStable();

    expect(app.classList.contains('has-cite-panel')).toBe(true);
    expect(app.querySelector(':scope > lorebase-citation-panel > aside.cite-panel')).not.toBeNull();

    panel.sheet.set(true);
    fixture.detectChanges();

    expect(app.classList.contains('has-cite-panel')).toBe(false);
    fixture.destroy();
  });
});
