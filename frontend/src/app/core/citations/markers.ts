import type { Citation } from '../models';

// The server's rules (rag/chat/citations.py): a marker group with the spaces
// before it, never the text of a Markdown link.
const MARKER_GROUP = /[ \t]*(?:\[\d{1,3}\])+(?!\()/g;
const FENCE_OPEN = /^[ \t]{0,3}(`{3,}|~{3,})/;

/** The answer without its citation markers, for a copy that travels without
 * its sources. Code is left alone: `arr[1]` there is not a marker. */
export function stripMarkers(markdown: string): string {
  const code = codeRanges(markdown);
  return markdown.replace(MARKER_GROUP, (group: string, offset: number) => {
    const bracket = offset + group.length - group.trimStart().length;
    return inside(bracket, code) ? group : '';
  });
}

/** While an answer streams in, a marker can arrive in pieces ("[", then
 * "1]"); the unfinished tail stays hidden until it is whole. */
export function hideIncompleteMarker(markdown: string): string {
  return markdown.replace(/\[\d{0,3}$/, '');
}

/** "ADR 0001 > Decision" as the reader sees it: "ADR 0001 › Decision". */
export function headingTrail(headingPath: string): string {
  return headingPath.split(' > ').join(' › ');
}

export function fileName(path: string): string {
  return path.split('/').pop() ?? path;
}

/** What the passage header calls a citation: its heading trail, or the file
 * when the passage sits above the first heading. */
export function citationTitle(citation: Citation): string {
  return citation.heading_path ? headingTrail(citation.heading_path) : fileName(citation.path);
}

/** A source chip's label in two parts. A document's own title is often long
 * and the same on every chip, so it is the part that gives way; the section
 * after it is what tells the chips apart. */
export function chipLabel(citation: Citation): { lead: string; section: string } {
  if (!citation.heading_path) return { lead: '', section: citation.path };
  const headings = citation.heading_path.split(' > ');
  const section = headings.pop() ?? '';
  return { lead: headings.join(' › '), section };
}

function codeRanges(text: string): [number, number][] {
  const fences: [number, number][] = [];
  let fence: string | null = null;
  let fenceStart = 0;
  let offset = 0;
  for (const line of text.split(/(?<=\n)/)) {
    const bare = line.replace(/\r?\n$/, '');
    if (fence === null) {
      const opening = FENCE_OPEN.exec(bare);
      if (opening) {
        fence = opening[1];
        fenceStart = offset;
      }
    } else if (new RegExp(`^[ \\t]{0,3}\\${fence[0]}{${fence.length},}[ \\t]*$`).test(bare)) {
      fences.push([fenceStart, offset + line.length]);
      fence = null;
    }
    offset += line.length;
  }
  if (fence !== null) fences.push([fenceStart, text.length]);

  const spans: [number, number][] = [];
  const runs = [...text.matchAll(/`+/g)].filter((run) => !inside(run.index, fences));
  for (let index = 0; index < runs.length; index++) {
    const opening = runs[index];
    const closing = runs.findIndex(
      (run, later) => later > index && run[0].length === opening[0].length,
    );
    if (closing < 0) continue;
    spans.push([opening.index, runs[closing].index + runs[closing][0].length]);
    index = closing;
  }
  return [...fences, ...spans];
}

function inside(position: number, ranges: [number, number][]): boolean {
  return ranges.some(([start, end]) => start <= position && position < end);
}
