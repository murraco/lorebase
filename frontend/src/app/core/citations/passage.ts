import { marked } from 'marked';

/** Inline elements a highlight may wrap whole, rather than cut into. */
const INLINE = new Set('B CODE DEL EM I KBD S SAMP SMALL SPAN STRONG SUB SUP U'.split(' '));

/**
 * A cited chunk rendered for reading, with the sentences that back the
 * answer wrapped in <mark>.
 *
 * `highlights` are [start, end) offsets into the chunk's raw Markdown, in
 * code points, chosen by the server. Rendering moves every offset, so each
 * highlight is found again by its text: its Markdown rendered on its own,
 * then searched in the passage's text with whitespace runs folded. A
 * highlight that can't be found (its sentence straddles an emphasis that
 * opens earlier) is dropped; the passage still shows.
 *
 * `sanitize` is Angular's HTML sanitizer: chunk text is the user's own notes,
 * still not something to inject unchecked.
 */
export function renderPassage(
  content: string,
  highlights: readonly (readonly number[])[],
  headingPath: string,
  sanitize: (html: string) => string,
): DocumentFragment {
  const fragment = parseHtml(
    sanitize(marked.parse(withoutOwnHeading(content, headingPath), { async: false })),
  );
  neutralizeLinks(fragment);

  const { text, nodes } = textOf(fragment);
  const folded = fold(text);
  const ranges: [number, number][] = [];
  let cursor = 0;
  // The server counts offsets in code points; String.slice counts UTF-16
  // units, which differ after any emoji.
  const points = Array.from(content);
  const ordered = [...highlights].sort((a, b) => a[0] - b[0]);
  for (const [start, end] of ordered) {
    const needle = fold(inlineText(points.slice(start, end).join(''))).text.trim();
    if (!needle) continue;
    const at = folded.text.indexOf(needle, cursor);
    if (at < 0) continue;
    ranges.push([folded.map[at], folded.map[at + needle.length - 1] + 1]);
    cursor = at + needle.length;
  }
  // Last first: wrapping splits text nodes after the range, never before it.
  for (const [start, end] of ranges.reverse()) {
    mark(fragment.ownerDocument, toRange(fragment.ownerDocument, nodes, start, end));
  }
  return fragment;
}

/** The chunk's own heading repeats the panel's title, so it leaves the body. */
function withoutOwnHeading(content: string, headingPath: string): string {
  const own = headingPath.split(' > ').pop()?.trim();
  const heading = /^[ \t]{0,3}#{1,6}[ \t]+(.*?)[ \t#]*(?:\r?\n|$)/.exec(content);
  return own && heading && heading[1].trim() === own ? content.slice(heading[0].length) : content;
}

function parseHtml(html: string): DocumentFragment {
  const template = document.createElement('template');
  template.innerHTML = html;
  return template.content;
}

/** Links in notes point at files and pages the app can't open, and images
 * would be fetched from wherever the note says: both become plain text. */
function neutralizeLinks(root: DocumentFragment): void {
  for (const link of Array.from(root.querySelectorAll('a'))) {
    const span = root.ownerDocument.createElement('span');
    span.className = 'cite-link';
    span.append(...Array.from(link.childNodes));
    link.replaceWith(span);
  }
  for (const image of Array.from(root.querySelectorAll('img'))) {
    image.replaceWith(image.getAttribute('alt') ?? '');
  }
}

function inlineText(markdown: string): string {
  return parseHtml(marked.parseInline(markdown, { async: false })).textContent ?? '';
}

interface TextNodeAt {
  node: Text;
  start: number;
}

function textOf(root: Node): { text: string; nodes: TextNodeAt[] } {
  const walker = root.ownerDocument!.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const nodes: TextNodeAt[] = [];
  let text = '';
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    nodes.push({ node: node as Text, start: text.length });
    text += (node as Text).data;
  }
  return { text, nodes };
}

/** Whitespace runs folded to one space, with each folded character's index
 * in the original text. */
function fold(text: string): { text: string; map: number[] } {
  let out = '';
  const map: number[] = [];
  for (let index = 0; index < text.length; index++) {
    const space = /\s/.test(text[index]);
    if (space && out.endsWith(' ')) continue;
    out += space ? ' ' : text[index];
    map.push(index);
  }
  return { text: out, map };
}

function toRange(doc: Document, nodes: TextNodeAt[], start: number, end: number): Range {
  const range = doc.createRange();
  const first = lastWhere(nodes, (n) => n.start <= start);
  const last = lastWhere(nodes, (n) => n.start < end);
  range.setStart(first.node, start - first.start);
  range.setEnd(last.node, end - last.start);
  return range;
}

function lastWhere(nodes: TextNodeAt[], test: (node: TextNodeAt) => boolean): TextNodeAt {
  for (let index = nodes.length - 1; index > 0; index--) {
    if (test(nodes[index])) return nodes[index];
  }
  return nodes[0];
}

function mark(doc: Document, range: Range): void {
  // A sentence that starts or ends with `code` or **bold** takes the whole
  // element, so one <mark> can surround it.
  while (range.startOffset === 0 && isInline(range.startContainer)) {
    range.setStartBefore(range.startContainer);
  }
  while (range.endOffset === nodeLength(range.endContainer) && isInline(range.endContainer)) {
    range.setEndAfter(range.endContainer);
  }
  try {
    range.surroundContents(doc.createElement('mark'));
  } catch {
    // The range cuts through an element: mark each piece of text instead.
    const pieces = textOf(range.commonAncestorContainer).nodes.filter(({ node }) =>
      range.intersectsNode(node),
    );
    for (const { node } of pieces.reverse()) {
      const from = node === range.startContainer ? range.startOffset : 0;
      const to = node === range.endContainer ? range.endOffset : node.length;
      if (from >= to) continue;
      const piece = doc.createRange();
      piece.setStart(node, from);
      piece.setEnd(node, to);
      piece.surroundContents(doc.createElement('mark'));
    }
  }
}

function isInline(node: Node): boolean {
  if (node.nodeType === Node.TEXT_NODE) return node.parentNode !== null;
  return node instanceof Element && INLINE.has(node.tagName) && node.parentNode !== null;
}

function nodeLength(node: Node): number {
  return node.nodeType === Node.TEXT_NODE ? (node as Text).length : node.childNodes.length;
}
