import {
  Directive,
  effect,
  ElementRef,
  inject,
  input,
  SecurityContext,
  untracked,
} from '@angular/core';
import { DomSanitizer } from '@angular/platform-browser';

import { CitationPanelService } from '../../core/citations/citation-panel.service';
import { hideIncompleteMarker } from '../../core/citations/markers';
import { MarkdownPipe } from '../../core/markdown/markdown.pipe';
import type { Citation } from '../../core/models';

/** Markers with the word they close ("sync.[1][2]"): kept on one line, so a
 * number never wraps away from its claim. */
const MARKER_RUN = /(\S{0,24}?)((?:\[\d{1,3}\])+)/g;
const ONE_MARKER = /\[(\d{1,3})\]/g;

/**
 * Renders an answer's Markdown with its citation markers as buttons.
 *
 * Not [innerHTML]: Angular's sanitizer would strip the buttons. The
 * Markdown is sanitized the same way first, and only then are the markers,
 * which this code builds itself, put into the text. Markers in code or in a
 * link's text stay text, and so does a number with no citation behind it,
 * which is what an answer saved before markers existed looks like.
 */
@Directive({
  selector: '[lorebaseAnswerProse]',
  host: { '(click)': 'onClick($event)' },
})
export class AnswerProseDirective {
  readonly content = input.required<string>({ alias: 'lorebaseAnswerProse' });
  readonly citations = input<readonly Citation[]>([]);
  readonly messageId = input.required<string>();
  /** Citations arrive with the end of the stream: until then a marker is
   * drawn, not offered. */
  readonly streaming = input(false);

  private readonly host = inject<ElementRef<HTMLElement>>(ElementRef);
  private readonly sanitizer = inject(DomSanitizer);
  private readonly panel = inject(CitationPanelService);
  private readonly markdown = new MarkdownPipe();

  constructor() {
    effect(() => {
      const streaming = this.streaming();
      const content = streaming ? hideIncompleteMarker(this.content()) : this.content();
      const count = this.citations().length;
      const html = this.sanitizer.sanitize(SecurityContext.HTML, this.markdown.transform(content));
      const template = document.createElement('template');
      template.innerHTML = html ?? '';
      insertMarkers(template.content, streaming ? null : count);
      this.host.nativeElement.replaceChildren(template.content);
      untracked(() => this.syncActive());
    });
    effect(() => {
      this.panel.open();
      this.syncActive();
    });
  }

  protected onClick(event: MouseEvent): void {
    const marker = (event.target as HTMLElement).closest<HTMLButtonElement>('button.cite-marker');
    if (!marker || !this.host.nativeElement.contains(marker)) return;
    const number = Number(marker.dataset['n']);
    const citation = this.citations()[number - 1];
    if (!citation) return;
    this.panel.toggle({ messageId: this.messageId(), number, citation, trigger: marker });
  }

  /** The marker that opened the passage shows it, the way its chip does. */
  private syncActive(): void {
    const trigger = this.panel.open()?.trigger;
    const markers = this.host.nativeElement.querySelectorAll('button.cite-marker');
    for (const marker of Array.from(markers)) {
      const active = marker === trigger;
      marker.classList.toggle('active', active);
      marker.setAttribute('aria-expanded', String(active));
    }
  }
}

/** `count` null: the answer is still streaming and has no citations yet. */
function insertMarkers(root: DocumentFragment, count: number | null): void {
  const doc = root.ownerDocument;
  const walker = doc.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const texts: Text[] = [];
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    if (!node.parentElement?.closest('a, code, pre, kbd, samp')) texts.push(node as Text);
  }
  for (const text of texts) {
    const replacement = withMarkers(doc, text.data, count);
    if (replacement) text.replaceWith(replacement);
  }
}

function withMarkers(doc: Document, data: string, count: number | null): DocumentFragment | null {
  const out = doc.createDocumentFragment();
  let position = 0;
  for (const run of data.matchAll(MARKER_RUN)) {
    const numbers = Array.from(run[2].matchAll(ONE_MARKER), (match) => Number(match[1]));
    if (!numbers.some((number) => isMarker(number, count))) continue;
    out.append(data.slice(position, run.index));
    const anchor = doc.createElement('span');
    anchor.className = 'cite-anchor';
    anchor.append(run[1]);
    for (const number of numbers) {
      anchor.append(isMarker(number, count) ? marker(doc, number, count === null) : `[${number}]`);
    }
    out.append(anchor);
    position = run.index + run[0].length;
  }
  if (position === 0) return null;
  out.append(data.slice(position));
  return out;
}

function isMarker(number: number, count: number | null): boolean {
  return number >= 1 && (count === null || number <= count);
}

function marker(doc: Document, number: number, pending: boolean): HTMLElement {
  if (pending) {
    const drawn = doc.createElement('span');
    drawn.className = 'cite-marker pending';
    drawn.textContent = String(number);
    drawn.setAttribute('aria-hidden', 'true');
    return drawn;
  }
  const button = doc.createElement('button');
  button.type = 'button';
  button.className = 'cite-marker';
  button.dataset['n'] = String(number);
  button.textContent = String(number);
  button.setAttribute('aria-label', `Source ${number}`);
  button.setAttribute('aria-expanded', 'false');
  return button;
}
