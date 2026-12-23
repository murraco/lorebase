import { describe, expect, it } from 'vitest';

import { renderPassage } from './passage';

const CONTENT = [
  '## Consequences',
  '',
  '**Gains:**',
  '',
  '- Zero new infrastructure: no second database to provision, secure, back',
  '  up, or monitor. `infra/scripts/backup.sh` covers vectors for free.',
  '- A chunk and its [embedding](notes/e.md) can never drift out of sync.',
  '- One less moving part.',
  '',
  '![a diagram](diagram.png)',
].join('\n');

const keep = (html: string) => html;

/** [start, end) of `sentence` in CONTENT, the way the server sends it: in
 * code points, not UTF-16 units. */
function span(sentence: string, content = CONTENT): number[] {
  const start = content.indexOf(sentence);
  if (start < 0) throw new Error(`not in the passage: ${sentence}`);
  const before = Array.from(content.slice(0, start)).length;
  return [before, before + Array.from(sentence).length];
}

function marks(fragment: DocumentFragment): string[] {
  return Array.from(fragment.querySelectorAll('mark'), (mark) =>
    (mark.textContent ?? '').replace(/\s+/g, ' '),
  );
}

describe('renderPassage', () => {
  it('marks each highlighted sentence, wrapped lines included', () => {
    const fragment = renderPassage(
      CONTENT,
      [
        span('A chunk and its [embedding](notes/e.md) can never drift out of sync.'),
        span(
          'Zero new infrastructure: no second database to provision, secure, back\n  up, or monitor.',
        ),
      ],
      'ADR 0001 > Consequences',
      keep,
    );

    expect(marks(fragment)).toEqual([
      'Zero new infrastructure: no second database to provision, secure, back up, or monitor.',
      'A chunk and its embedding can never drift out of sync.',
    ]);
  });

  it('counts offsets in code points, so an emoji before the sentence moves nothing', () => {
    const content = 'Ship it 🚀 today. Zero new infrastructure: no second database to provision.';
    const fragment = renderPassage(
      content,
      [span('Zero new infrastructure: no second database to provision.', content)],
      '',
      keep,
    );

    expect(marks(fragment)).toEqual(['Zero new infrastructure: no second database to provision.']);
  });

  it('puts one mark around a sentence that starts with code', () => {
    const fragment = renderPassage(
      CONTENT,
      [span('`infra/scripts/backup.sh` covers vectors for free.')],
      'ADR 0001 > Consequences',
      keep,
    );

    const [mark] = Array.from(fragment.querySelectorAll('mark'));
    expect(mark.firstElementChild?.tagName).toBe('CODE');
    expect(mark.textContent).toBe('infra/scripts/backup.sh covers vectors for free.');
  });

  it('puts one mark around a sentence that starts in bold', () => {
    const content = '**Use pgvector** as the store. Nothing else.';
    const fragment = renderPassage(
      content,
      [span('**Use pgvector** as the store.', content)],
      '',
      keep,
    );

    expect(fragment.querySelectorAll('mark')).toHaveLength(1);
    expect(marks(fragment)).toEqual(['Use pgvector as the store.']);
  });

  it('leaves out its own heading, which the panel already shows as its title', () => {
    const own = renderPassage(CONTENT, [], 'ADR 0001 > Consequences', keep);
    const other = renderPassage(CONTENT, [], 'ADR 0001 > Decision', keep);

    expect(own.querySelector('h2')).toBeNull();
    expect(other.querySelector('h2')?.textContent).toBe('Consequences');
  });

  it('turns links and images into plain text', () => {
    const fragment = renderPassage(CONTENT, [], 'ADR 0001 > Consequences', keep);

    expect(fragment.querySelector('a, img')).toBeNull();
    expect(fragment.querySelector('.cite-link')?.textContent).toBe('embedding');
    expect(fragment.textContent).toContain('a diagram');
  });

  it('still shows the passage when a highlight cannot be found in it', () => {
    const content = 'Plain *start of emphasis. Still emphasis* end.';
    const fragment = renderPassage(content, [span('Still emphasis* end.', content)], '', keep);

    expect(fragment.querySelector('mark')).toBeNull();
    expect(fragment.textContent).toContain('Still emphasis end.');
  });

  it('shows a citation saved before highlights existed as it is', () => {
    const fragment = renderPassage(CONTENT, [], 'ADR 0001 > Consequences', keep);

    expect(fragment.querySelector('mark')).toBeNull();
    expect(fragment.querySelectorAll('li')).toHaveLength(3);
  });

  it('runs the rendered Markdown through the sanitizer it is given', () => {
    const fragment = renderPassage('Text.', [], '', () => '<p>sanitized</p>');

    expect(fragment.textContent).toBe('sanitized');
  });
});
