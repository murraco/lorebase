from rag.chat.citations import (
    find_markers,
    render_markers,
    split_sentences,
    strip_markers,
    supporting_spans,
)

PASSAGE = """## Consequences

**Gains:**
- Zero new infrastructure: no second database to provision, secure, back
  up, or monitor. `infra/scripts/backup.sh` covers vectors for free.
- A chunk and its embedding can never drift out of sync: they're written
  in the same transaction, not by a reconciliation process between two systems.

```python
vectors = index.search(query)  # never a sentence
```
"""


def _texts(text: str, spans: list[tuple[int, int]]) -> list[str]:
    return [text[start:end] for start, end in spans]


def test_finds_markers_with_the_claim_each_one_closes() -> None:
    answer = "Postgres stores the vectors.[1] It needs no second database.[2]"

    markers = find_markers(answer, {1, 2})

    assert [marker.notes for marker in markers] == [(1,), (2,)]
    assert [marker.claim for marker in markers] == [
        "Postgres stores the vectors.",
        "It needs no second database.",
    ]


def test_reads_adjacent_and_comma_separated_markers_as_one_group() -> None:
    answer = "Both hold.[2][1] Also this [3, 1]."

    markers = find_markers(answer, {1, 2, 3})

    assert [marker.notes for marker in markers] == [(2, 1), (3, 1)]


def test_drops_numbers_of_notes_the_model_was_never_given() -> None:
    answer = "Real.[1] Invented.[7] Mixed.[1][9]"

    markers = find_markers(answer, {1})

    assert [marker.notes for marker in markers] == [(1,), (), (1,)]
    assert render_markers(answer, markers, {1: 1}) == "Real.[1] Invented. Mixed.[1]"


def test_renumbers_markers_in_display_order_and_glues_them_to_the_claim() -> None:
    answer = "Second hit first. [3] Then the top one [2][3]."

    markers = find_markers(answer, {1, 2, 3})

    assert render_markers(answer, markers, {2: 1, 3: 2}) == (
        "Second hit first.[2] Then the top one[1][2]."
    )


def test_leaves_markers_inside_code_alone() -> None:
    answer = "Use `items[1]` here.[1]\n\n```\nrows[2] = x\n```\n"

    markers = find_markers(answer, {1, 2})

    assert [marker.notes for marker in markers] == [(1,)]
    assert render_markers(answer, markers, {1: 1}) == answer


def test_an_index_glued_to_a_word_is_prose_unless_it_cites_a_real_note() -> None:
    answer = "Read arr[0] then pgvector[1]."

    markers = find_markers(answer, {1})

    assert [marker.notes for marker in markers] == [(1,)]
    assert render_markers(answer, markers, {1: 1}) == answer


def test_a_bracketed_number_before_a_parenthesis_is_a_link() -> None:
    assert find_markers("See [1](https://example.com).", {1}) == []


def test_strip_markers_removes_them_outside_code_only() -> None:
    text = "Postgres stores it.[1][2] Code `a[1]` stays."

    assert strip_markers(text) == "Postgres stores it. Code `a[1]` stays."


def test_splits_list_items_into_sentences_across_wrapped_lines() -> None:
    sentences = _texts(PASSAGE, split_sentences(PASSAGE))

    assert sentences == [
        "**Gains:**",
        "Zero new infrastructure: no second database to provision, secure, back\n  up, or monitor.",
        "`infra/scripts/backup.sh` covers vectors for free.",
        "A chunk and its embedding can never drift out of sync: they're written\n"
        "  in the same transaction, not by a reconciliation process between two systems.",
    ]


def test_does_not_split_after_common_abbreviations() -> None:
    text = "Some stores, e.g. Qdrant, are separate. Postgres vs. Qdrant is the question."

    assert _texts(text, split_sentences(text)) == [
        "Some stores, e.g. Qdrant, are separate.",
        "Postgres vs. Qdrant is the question.",
    ]


def test_picks_the_sentence_that_backs_each_claim() -> None:
    spans = supporting_spans(
        PASSAGE,
        [
            "That also means no second database to provision, secure, back up or monitor.",
            "A chunk and its embedding never drift apart, being written in one transaction.",
        ],
    )

    assert _texts(PASSAGE, spans) == [
        "Zero new infrastructure: no second database to provision, secure, back\n  up, or monitor.",
        "A chunk and its embedding can never drift out of sync: they're written\n"
        "  in the same transaction, not by a reconciliation process between two systems.",
    ]


def test_highlights_nothing_when_no_sentence_shares_two_words_with_the_claim() -> None:
    assert supporting_spans(PASSAGE, ["Pricing is per seat."]) == []
    assert supporting_spans(PASSAGE, []) == []


def test_the_same_inputs_always_give_the_same_spans() -> None:
    claims = ["The vectors are covered by the backup script for free."]

    first = supporting_spans(PASSAGE, claims)

    assert first == supporting_spans(PASSAGE, claims)
    assert _texts(PASSAGE, first) == ["`infra/scripts/backup.sh` covers vectors for free."]


def test_spans_count_code_points_which_the_browser_converts() -> None:
    # The emoji is one code point here and two UTF-16 units in JavaScript:
    # frontend/src/app/core/citations/passage.ts slices by code point too.
    passage = "Ship it 🚀 today. Zero new infrastructure: no second database to provision."

    spans = supporting_spans(passage, ["No second database to provision, zero infrastructure."])

    assert spans == [(17, 74)]
    assert _texts(passage, spans) == ["Zero new infrastructure: no second database to provision."]
