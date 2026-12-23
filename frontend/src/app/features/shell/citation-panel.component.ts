import {
  afterNextRender,
  Component,
  effect,
  ElementRef,
  inject,
  Injector,
  SecurityContext,
  signal,
  untracked,
  viewChild,
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { DomSanitizer } from '@angular/platform-browser';
import { NavigationStart, Router } from '@angular/router';
import { filter } from 'rxjs';

import { CitationPanelService } from '../../core/citations/citation-panel.service';
import { citationTitle, fileName } from '../../core/citations/markers';
import { renderPassage } from '../../core/citations/passage';

/** How far the sheet must be pulled down before letting go closes it. */
const DISMISS_DRAG_PX = 80;
/** Where a marker hidden by the sheet lands: just above it, as in the mock. */
const ABOVE_SHEET_PX = 62;

/**
 * The cited passage: a column beside the answer on a wide screen, a sheet
 * from the bottom on a narrow one. Mounted by the shell, because as a column
 * it is part of the app's grid, not of the chat page.
 */
@Component({
  selector: 'lorebase-citation-panel',
  templateUrl: './citation-panel.component.html',
  styleUrl: './citation-panel.component.css',
  host: { '(document:keydown)': 'onKeydown($event)' },
})
export class CitationPanelComponent {
  protected readonly panel = inject(CitationPanelService);
  private readonly sanitizer = inject(DomSanitizer);
  private readonly injector = inject(Injector);
  private readonly container = viewChild<ElementRef<HTMLElement>>('container');
  private readonly heading = viewChild<ElementRef<HTMLElement>>('heading');
  private readonly body = viewChild<ElementRef<HTMLElement>>('body');

  protected readonly title = citationTitle;
  protected readonly fileName = fileName;
  protected readonly dragOffset = signal(0);
  private dragStartY: number | null = null;

  constructor() {
    effect(() => {
      const open = this.panel.open();
      const body = this.body()?.nativeElement;
      if (!open || !body) return;
      const { content, highlights, heading_path } = open.citation;
      body.replaceChildren(
        renderPassage(content, highlights ?? [], heading_path, (html) => this.sanitize(html)),
      );
      body.scrollTop = 0;
    });

    // Focus moves into the passage whenever one opens or replaces another.
    effect(() => {
      const open = this.panel.open();
      if (!open) return;
      untracked(() => this.dragOffset.set(0));
      afterNextRender(
        () => {
          this.heading()?.nativeElement.focus({ preventScroll: true });
          this.reveal(open.trigger);
        },
        { injector: this.injector },
      );
    });

    inject(Router)
      .events.pipe(
        filter((event) => event instanceof NavigationStart),
        takeUntilDestroyed(),
      )
      .subscribe(() => this.panel.close(false));
  }

  protected onKeydown(event: KeyboardEvent): void {
    if (!this.panel.open() || event.defaultPrevented) return;
    const container = this.container()?.nativeElement;
    if (event.key === 'Escape') {
      // Another dialog on top (system status, a confirmation) owns Escape.
      const modals = Array.from(document.querySelectorAll('[aria-modal="true"]'));
      if (modals.some((modal) => modal !== container)) return;
      event.preventDefault();
      this.panel.close();
    } else if (event.key === 'Tab' && this.panel.sheet() && container) {
      this.trapFocus(event, container);
    }
  }

  protected startDrag(event: PointerEvent): void {
    if (!this.panel.sheet() || event.button !== 0) return;
    if ((event.target as HTMLElement).closest('button')) return;
    this.dragStartY = event.clientY;
    // Keeps the drag going when the finger leaves the head.
    if (event.pointerId !== undefined) {
      (event.currentTarget as HTMLElement).setPointerCapture?.(event.pointerId);
    }
  }

  protected drag(event: PointerEvent): void {
    if (this.dragStartY === null) return;
    this.dragOffset.set(Math.max(0, event.clientY - this.dragStartY));
  }

  protected endDrag(): void {
    if (this.dragStartY === null) return;
    this.dragStartY = null;
    if (this.dragOffset() > DISMISS_DRAG_PX) {
      this.panel.close();
    } else {
      this.dragOffset.set(0);
    }
  }

  private sanitize(html: string): string {
    return this.sanitizer.sanitize(SecurityContext.HTML, html) ?? '';
  }

  /** The sheet is modal: Tab cycles inside it instead of reaching the page
   * the scrim covers. */
  private trapFocus(event: KeyboardEvent, container: HTMLElement): void {
    const stops = Array.from(container.querySelectorAll<HTMLElement>('button, [tabindex="0"]'));
    if (stops.length === 0) return;
    const first = stops[0];
    const last = stops[stops.length - 1];
    const active = document.activeElement;
    if (!container.contains(active)) {
      event.preventDefault();
      first.focus();
    } else if (event.shiftKey && (active === first || active === this.heading()?.nativeElement)) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && active === last) {
      event.preventDefault();
      first.focus();
    }
  }

  /** Keeps the marker that opened the passage in view: the column beside
   * the answer narrows the text and moves it, the sheet can cover it. */
  private reveal(trigger: HTMLElement | null): void {
    const thread = trigger?.closest<HTMLElement>('.thread');
    if (!trigger || !thread) return;
    const box = trigger.getBoundingClientRect();
    const view = thread.getBoundingClientRect();
    const sheetTop = this.panel.sheet()
      ? this.container()?.nativeElement.getBoundingClientRect().top
      : undefined;
    const bottom = sheetTop ?? view.bottom;
    if (box.top >= view.top && box.bottom <= bottom - 8) return;
    const target = sheetTop !== undefined ? sheetTop - ABOVE_SHEET_PX : view.top + view.height / 3;
    const reduce = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    thread.scrollTo({
      top: thread.scrollTop + box.top - target,
      behavior: reduce ? 'auto' : 'smooth',
    });
  }
}
