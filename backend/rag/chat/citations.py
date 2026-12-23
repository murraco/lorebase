"""Inline citation markers, and the sentences of a cited passage that back
each claim.

The model writes `[n]` right after a claim, n being the number of a note it
was shown (see prompting.build_context). Nothing here trusts that output: a
marker survives only if n is a note of this turn, survivors are renumbered in
display order, and the sentences a reader sees highlighted are chosen here by
lexical overlap with the claim, not by the model.
"""

import math
import re
from collections import Counter
from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass

_ONE_MARKER = r"\[[ \t]*\d{1,3}(?:[ \t]*,[ \t]*\d{1,3})*[ \t]*\]"
# One or more adjacent markers ("[2][4]", "[2, 4]") with the spaces before
# them; not followed by "(", which would make it a Markdown link.
_MARKER_GROUP = re.compile(rf"[ \t]*{_ONE_MARKER}(?:[ \t]*{_ONE_MARKER})*(?!\()")
_FENCE_OPEN = re.compile(r"[ \t]{0,3}(`{3,}|~{3,})")
_BACKTICKS = re.compile(r"`+")
_NUMBER = re.compile(r"\d+")


@dataclass(frozen=True)
class Marker:
    """A marker group in the answer: its span (with the spaces before it),
    the valid note numbers it cites and the claim it closes."""

    start: int
    end: int
    notes: tuple[int, ...]
    claim: str


def find_markers(answer: str, valid_notes: Collection[int]) -> list[Marker]:
    """Every citation marker outside code, keeping only note numbers in
    `valid_notes`. A bracketed number glued to a word that cites nothing
    valid ("arr[0]") is prose, not a citation, and is left alone."""
    markers: list[Marker] = []
    cut = 0
    for match in _marker_matches(answer):
        text = match.group()
        bracket = match.start() + len(text) - len(text.lstrip(" \t"))
        numbers = [int(n) for n in _NUMBER.findall(text)]
        glued = bracket == match.start() and bracket > 0 and _is_word(answer[bracket - 1])
        if glued and not all(n in valid_notes for n in numbers):
            continue
        notes = tuple(dict.fromkeys(n for n in numbers if n in valid_notes))
        markers.append(
            Marker(match.start(), match.end(), notes, _claim(answer[cut : match.start()]))
        )
        cut = match.end()
    return markers


def render_markers(answer: str, markers: Sequence[Marker], display: Mapping[int, int]) -> str:
    """The answer with each marker group rewritten as `[a][b]` in display
    numbers, glued to the text before it; a group left with no valid note
    disappears, with the spaces before it."""
    parts: list[str] = []
    position = 0
    for marker in markers:
        parts.append(answer[position : marker.start])
        numbers = sorted({display[n] for n in marker.notes if n in display})
        parts.append("".join(f"[{n}]" for n in numbers))
        position = marker.end
    parts.append(answer[position:])
    return "".join(parts)


def strip_markers(text: str) -> str:
    """The text without citation markers, for places that have no sources
    to point at (the rewrite transcript, the copy of an answer)."""
    parts: list[str] = []
    position = 0
    for match in _marker_matches(text):
        parts.append(text[position : match.start()])
        position = match.end()
    parts.append(text[position:])
    return "".join(parts)


def supporting_spans(passage: str, claims: Sequence[str]) -> list[tuple[int, int]]:
    """For each claim, the sentence of `passage` that shares the most
    informative words with it (at least two), as [start, end) offsets into
    `passage`, counted in code points (JavaScript counts UTF-16 units, so the
    frontend converts). Deterministic: words are weighted by how rare they are
    among the passage's own sentences, ties go to the shorter, then the earlier
    sentence."""
    sentences = split_sentences(passage)
    if not sentences or not claims:
        return []
    sentence_terms = [_terms(passage[start:end]) for start, end in sentences]
    document_frequency = Counter(term for terms in sentence_terms for term in terms)
    count = len(sentences)
    weight = {term: math.log(1 + count / df) for term, df in document_frequency.items()}

    chosen: set[tuple[int, int]] = set()
    for claim in claims:
        claim_terms = _terms(claim)
        best: tuple[tuple[float, int], int] | None = None
        for index, terms in enumerate(sentence_terms):
            shared = claim_terms & terms
            if len(shared) < _MIN_SHARED_TERMS:
                continue
            key = (sum(weight[term] for term in sorted(shared)), -len(terms))
            if best is None or key > best[0]:
                best = (key, index)
        if best is not None:
            chosen.add(sentences[best[1]])
    return sorted(chosen)


_MIN_SHARED_TERMS = 2

_LIST_ITEM = re.compile(r"[ \t]*(?:>[ \t]?)*(?:[-*+]|\d{1,9}[.)])[ \t]+")
_QUOTE = re.compile(r"[ \t]*(?:>[ \t]?)+")
_HEADING = re.compile(r"[ \t]{0,3}#{1,6}(?:[ \t]|$)")
_TABLE_ROW = re.compile(r"[ \t]*\|")
_RULE = re.compile(r"[ \t]{0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$")
_TERMINAL = re.compile(r"[.!?][\"'”’)\]*_]*\s+")
# Skipped before deciding whether a sentence starts: quotes, brackets and
# emphasis. Inline code counts as a start whatever its case.
_OPENING = "\"'“‘([*_¿¡"
_ABBREVIATION = re.compile(r"(?:\be\.g|\bi\.e|\bvs|\bcf|\bDr|\bMrs?|\bMs|\bFig)$", re.IGNORECASE)


def split_sentences(text: str) -> list[tuple[int, int]]:
    """Sentence spans of a Markdown passage, as offsets into `text`.
    Paragraphs and list items are split at sentence ends (lines wrapped
    inside them don't count); list and quote markers are left outside the
    spans; headings, tables, rules and fenced code give no sentences."""
    spans: list[tuple[int, int]] = []
    block: list[int] | None = None
    fence: str | None = None
    offset = 0

    def flush() -> None:
        nonlocal block
        if block is not None:
            spans.extend(_sentences_in(text, block[0], block[1]))
        block = None

    for line in text.splitlines(keepends=True):
        bare = line.rstrip("\r\n")
        line_start, line_end = offset, offset + len(bare)
        offset += len(line)
        if fence is not None:
            if re.fullmatch(rf"[ \t]{{0,3}}{re.escape(fence[0])}{{{len(fence)},}}[ \t]*", bare):
                fence = None
            continue
        opening = _FENCE_OPEN.match(bare)
        if opening:
            flush()
            fence = opening.group(1)
            continue
        if not bare.strip() or any(p.match(bare) for p in (_HEADING, _TABLE_ROW, _RULE)):
            flush()
            continue
        item = _LIST_ITEM.match(bare)
        if item:
            flush()
            block = [line_start + item.end(), line_end]
            continue
        if block is None:
            quote = _QUOTE.match(bare)
            indent = quote.end() if quote else len(bare) - len(bare.lstrip())
            block = [line_start + indent, line_end]
        else:
            block[1] = line_end
    flush()
    return spans


def _sentences_in(text: str, start: int, end: int) -> Iterator[tuple[int, int]]:
    sentence_start = start
    for match in _TERMINAL.finditer(text, start, end):
        following = match.end()
        while following < end and text[following] in _OPENING:
            following += 1
        if following >= end:
            continue
        first = text[following]
        if not (first == "`" or first.isupper() or first.isdigit()):
            continue
        if _ABBREVIATION.search(text, sentence_start, match.start()):
            continue
        yield from _trimmed(text, sentence_start, match.end())
        sentence_start = match.end()
    yield from _trimmed(text, sentence_start, end)


def _trimmed(text: str, start: int, end: int) -> Iterator[tuple[int, int]]:
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    if any(character.isalnum() for character in text[start:end]):
        yield start, end


_ANSWER_BREAK = re.compile(r"[.!?][\"'”’)\]]*\s+|\n")


def _claim(segment: str) -> str:
    """The last sentence of the text before a marker: what the marker cites."""
    body = segment.rstrip()
    core = body.rstrip(".!?:;,")
    breaks = list(_ANSWER_BREAK.finditer(core))
    return body[breaks[-1].end() if breaks else 0 :].strip()


def _marker_matches(text: str) -> Iterator[re.Match[str]]:
    code = _code_ranges(text)
    for match in _MARKER_GROUP.finditer(text):
        bracket = match.start() + len(match.group()) - len(match.group().lstrip(" \t"))
        if not _inside(bracket, code):
            yield match


def _code_ranges(text: str) -> list[tuple[int, int]]:
    """Fenced blocks and inline code spans: `[0]` in there is code."""
    fences: list[tuple[int, int]] = []
    fence: str | None = None
    fence_start = 0
    offset = 0
    for line in text.splitlines(keepends=True):
        bare = line.rstrip("\r\n")
        if fence is None:
            opening = _FENCE_OPEN.match(bare)
            if opening:
                fence, fence_start = opening.group(1), offset
        elif re.fullmatch(rf"[ \t]{{0,3}}{re.escape(fence[0])}{{{len(fence)},}}[ \t]*", bare):
            fences.append((fence_start, offset + len(line)))
            fence = None
        offset += len(line)
    if fence is not None:
        fences.append((fence_start, len(text)))

    spans: list[tuple[int, int]] = []
    runs = [run for run in _BACKTICKS.finditer(text) if not _inside(run.start(), fences)]
    index = 0
    while index < len(runs):
        opening_run = runs[index]
        closing = next(
            (
                later
                for later in range(index + 1, len(runs))
                if len(runs[later].group()) == len(opening_run.group())
            ),
            None,
        )
        if closing is None:
            index += 1
            continue
        spans.append((opening_run.start(), runs[closing].end()))
        index = closing + 1
    return fences + spans


def _inside(position: int, ranges: Sequence[tuple[int, int]]) -> bool:
    return any(start <= position < end for start, end in ranges)


def _is_word(character: str) -> bool:
    return character.isalnum() or character == "_"


_WORD = re.compile(r"[^\W_]+")
# English and Spanish function words: the notes are often in Spanish.
_STOPWORDS = frozenset(
    """
    a about above after again against all also am an and any are as at be because been before
    being below between both but by can could d did do does doing down during each few for from
    further had has have having he her here hers herself him himself his how i if in into is it
    its itself just ll m me more most my myself no nor not now of off on once only or other our
    ours ourselves out over own re s same she should so some such t than that the their theirs
    them themselves then there these they this those through to too under until up us ve very
    was we were what when where which while who whom why will with would you your yours
    yourself yourselves
    al algo como con cual cuando de del desde donde e el ella ellas ellos en entre era es esa
    ese eso esta este esto estos fue ha hay la las le les lo los mas más me mi muy no nos o otra
    otro para pero por porque que qué se sea ser si sí sin sobre son su sus también te tiene un
    una uno unos y ya
    """.split()  # noqa: SIM905 -- 200 words read better as text than as literals
)


def _terms(text: str) -> set[str]:
    return {
        _stem(word)
        for word in _WORD.findall(text.lower())
        if word not in _STOPWORDS and (len(word) > 1 or word.isdigit())
    }


def _stem(word: str) -> str:
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word
