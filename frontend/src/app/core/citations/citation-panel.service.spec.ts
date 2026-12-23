import { afterEach, describe, expect, it, vi } from 'vitest';

import { CitationPanelService, SHEET_QUERY } from './citation-panel.service';

// The shell's grid (shell.component.css): a 250px rail, the answer, a 400px panel.
// The chat page pads the answer by 28px on each side.
const RAIL = 250;
const PANEL = 400;
const PAGE_PADDING = 56;

function stubMatchMedia(matches: boolean) {
  const listeners: ((event: { matches: boolean }) => void)[] = [];
  const matchMedia = vi.fn().mockReturnValue({
    matches,
    addEventListener: (_type: string, listener: (event: { matches: boolean }) => void) =>
      listeners.push(listener),
  });
  vi.stubGlobal('matchMedia', matchMedia);
  return { matchMedia, change: (next: boolean) => listeners.forEach((l) => l({ matches: next })) };
}

describe('CitationPanelService', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('opens the passage as a sheet while the sheet query matches, and beside the answer after', () => {
    const { matchMedia, change } = stubMatchMedia(true);

    const panel = new CitationPanelService();

    expect(matchMedia).toHaveBeenCalledWith(SHEET_QUERY);
    expect(panel.sheet()).toBe(true);
    change(false);
    expect(panel.sheet()).toBe(false);
  });

  it('switches to the side panel only where the answer keeps at least 470px beside it', () => {
    const breakpoint = Number(/max-width:\s*(\d+)px/.exec(SHEET_QUERY)?.[1]);
    const firstSideWidth = breakpoint + 1;

    expect(firstSideWidth - RAIL - PANEL - PAGE_PADDING).toBeGreaterThanOrEqual(470);
  });
});
