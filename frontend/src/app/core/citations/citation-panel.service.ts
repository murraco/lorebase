import { computed, Injectable, signal } from '@angular/core';

import type { Citation } from '../models';

export interface OpenCitation {
  /** The answer the citation belongs to. */
  messageId: string;
  /** Its number under that answer, the same one its markers show. */
  number: number;
  citation: Citation;
  /** The marker or chip that opened it: focus goes back there on close. */
  trigger: HTMLElement | null;
}

/** Below this width the passage opens as a sheet from the bottom instead of
 * a column beside the answer, which would leave the answer too narrow to
 * read next to a 400px panel and the 250px rail (just above it the answer
 * keeps about 475px). */
export const SHEET_QUERY = '(max-width: 1180px)';

/** The one cited passage on screen. Shared by the chat page, which owns the
 * markers and chips, and the shell, which lays the panel out beside the
 * page or over it. */
@Injectable({ providedIn: 'root' })
export class CitationPanelService {
  readonly open = signal<OpenCitation | null>(null);
  readonly sheet = signal(false);
  /** Open beside the answer, as a column of the app's grid. */
  readonly side = computed(() => this.open() !== null && !this.sheet());

  constructor() {
    // Guarded: the unit tests run in jsdom, which has no matchMedia.
    if (typeof window.matchMedia !== 'function') return;
    const query = window.matchMedia(SHEET_QUERY);
    this.sheet.set(query.matches);
    query.addEventListener('change', (event) => this.sheet.set(event.matches));
  }

  /** A marker closes the passage only it opened; a chip, which shows its
   * citation as open whatever opened it, closes that citation. */
  toggle(next: OpenCitation, { byCitation = false } = {}): void {
    const current = this.open();
    const same =
      current !== null &&
      current.messageId === next.messageId &&
      current.number === next.number &&
      (byCitation || current.trigger === next.trigger);
    if (same) {
      this.close();
      return;
    }
    this.open.set(next);
  }

  isOpen(messageId: string, number: number): boolean {
    const current = this.open();
    return current !== null && current.messageId === messageId && current.number === number;
  }

  close(restoreFocus = true): void {
    const current = this.open();
    if (!current) return;
    this.open.set(null);
    if (restoreFocus && current.trigger?.isConnected) current.trigger.focus();
  }
}
