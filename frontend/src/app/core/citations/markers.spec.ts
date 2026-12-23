import { describe, expect, it } from 'vitest';

import type { Citation } from '../models';
import {
  chipLabel,
  citationTitle,
  headingTrail,
  hideIncompleteMarker,
  stripMarkers,
} from './markers';

function citation(overrides: Partial<Citation>): Citation {
  return {
    id: 'c1',
    chunk: 'ch1',
    path: 'docs/adr/0001-pgvector-over-qdrant.md',
    heading_path: '',
    source_name: 'docs',
    start_line: 1,
    end_line: 2,
    content: '',
    highlights: [],
    ...overrides,
  };
}

describe('stripMarkers', () => {
  it('drops every marker, with the spaces before it', () => {
    expect(stripMarkers('One transaction.[1][2] No drift [3].')).toBe('One transaction. No drift.');
  });

  it('leaves code alone', () => {
    const markdown = 'Read `arr[1]` first.[2]\n\n```\nx = arr[1]\n```\n';
    expect(stripMarkers(markdown)).toBe('Read `arr[1]` first.\n\n```\nx = arr[1]\n```\n');
  });

  it('leaves a Markdown link alone', () => {
    expect(stripMarkers('See [1](notes/a.md).')).toBe('See [1](notes/a.md).');
  });
});

describe('hideIncompleteMarker', () => {
  it('hides a marker cut off at the end of what has streamed so far', () => {
    expect(hideIncompleteMarker('In sync.[')).toBe('In sync.');
    expect(hideIncompleteMarker('In sync.[1')).toBe('In sync.');
  });

  it('keeps a complete marker and ordinary brackets', () => {
    expect(hideIncompleteMarker('In sync.[1]')).toBe('In sync.[1]');
    expect(hideIncompleteMarker('See [the ADR')).toBe('See [the ADR');
  });
});

describe('citationTitle', () => {
  it('shows the heading path with a quieter separator', () => {
    expect(headingTrail('ADR 0001 > Decision')).toBe('ADR 0001 › Decision');
    expect(citationTitle(citation({ heading_path: 'ADR 0001 > Decision' }))).toBe(
      'ADR 0001 › Decision',
    );
  });

  it('falls back to the file name above the first heading', () => {
    expect(citationTitle(citation({}))).toBe('0001-pgvector-over-qdrant.md');
  });
});

describe('chipLabel', () => {
  it('keeps the section apart from the document title that gives way first', () => {
    const heading = 'ADR 0001: pgvector instead of a dedicated vector database > Consequences';
    expect(chipLabel(citation({ heading_path: heading }))).toEqual({
      lead: 'ADR 0001: pgvector instead of a dedicated vector database',
      section: 'Consequences',
    });
    expect(chipLabel(citation({ heading_path: 'Guide > Setup > Docker' }))).toEqual({
      lead: 'Guide › Setup',
      section: 'Docker',
    });
  });

  it('shows a single heading or the path whole', () => {
    expect(chipLabel(citation({ heading_path: 'Lorebase' }))).toEqual({
      lead: '',
      section: 'Lorebase',
    });
    expect(chipLabel(citation({}))).toEqual({
      lead: '',
      section: 'docs/adr/0001-pgvector-over-qdrant.md',
    });
  });
});
