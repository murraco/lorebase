# ADR 0004: Server-verified citations via structured tool-use

**Status:** Accepted

## Context

The original requirement was that every answer must cite real sources, but simply *asking* the model for citations in the prompt has no enforcement mechanism. An LLM can still fabricate a plausible-looking `chunk_id`, cite a chunk from an earlier turn that's no longer in context, or hallucinate a citation entirely, and a prompt instruction can't stop any of that.

## Decision

The LLM answers through a structured tool (`ANSWER_TOOL`) whose one field is `answer`, in Markdown. The chunks it gets as context are numbered notes, and it cites as it writes: `[n]` right after each sentence that uses note n. Before anything is persisted, `save_answer` in `rag/chat/service.py` reads those markers (`rag/chat/citations.py`) and keeps only numbers that belong to this turn's notes, the exact set of chunks that were actually sent to the model. A marker with any other number (typo'd, left over from an earlier turn, or invented outright) is removed from the text and never becomes a `Citation` row. Surviving citations are ordered by retrieval rank (not by the order the model happened to cite them) and the markers are renumbered to match, so the number a reader sees in the text and under the answer is the same, and the order means "how the retriever ranked this." For each citation the server also stores which sentences of the chunk back the cited claims, picked by word overlap weighted by rarity (no LLM call), so the reader sees which part of the passage supports the answer.

## Consequences

**Gains:**
- A citation is a guarantee, not a prompt request: it is structurally impossible for a persisted `Citation` to point at a chunk that wasn't in the model's real context, regardless of what the model claims.
- The check is a plain set-membership test, not another LLM call, so there is no added cost or latency to enforce it.
- A marker sits next to the claim it supports, so a reader can check one sentence against its source. The parser accepts only numbers the server handed out and skips code, so a malformed or invented marker can't become a citation.

**Costs / accepted limitations:**
- Doesn't verify the *content* of the answer against the chunk, only that a cited chunk was genuinely in context. A model can still misrepresent what a real, correctly-cited chunk says; that's what `faithfulness` (a RAGAS metric, see `docs/status.md`) is for, not this mechanism.
- Requires an LLM provider that supports forced tool use with a strict schema, a hard dependency on this specific capability, not something every provider offers equally well.
- The highlighted sentences are a lexical match, not an entailment check: a claim paraphrased in other words can get no highlight, and its passage then shows without one.

**Migration trigger:** none anticipated. This is a foundational mechanism, not a placeholder. It would need to change only if a future LLM provider lacks reliable structured tool-use output, at which point the validation logic itself (each marker's number looked up in this turn's notes) stays the same; only how the model's output is obtained would change.
