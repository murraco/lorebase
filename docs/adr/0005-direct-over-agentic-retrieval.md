# ADR 0005: Direct retrieval instead of agentic retrieval

**Status:** Accepted

## Context

The original plan described two query flows that contradicted each other. One was agentic retrieval: the LLM decides what to search for, via tool use, possibly issuing several searches before answering. The other was direct retrieval, where the query is embedded and searched once and the LLM only ever sees the results. The first version shipped with direct retrieval and query rewriting, deferring the choice until an evaluation harness existed (`backend/rag/evaluation/`, run with `manage.py evaluate`) to decide with data instead of intuition.

## Decision

Direct retrieval is what's wired into the app. Both strategies are implemented (`ask_with_contexts()` for direct, `ask_agentic()` for agentic, sharing one contract so `manage.py evaluate --strategy {direct,agentic}` picks between them with no conditional logic beyond which function to call), so the choice can be measured instead of argued.

A first comparison, run on private notes, favored direct, but it timed only direct's answering call against agentic's whole loop, and its data cannot be published, so its numbers were withdrawn. The harness now measures both paths the same way, wall time and tokens for the whole request with every model call and every search included, over a 30-question golden set on Lorebase's own documents, with the same judge model for both. That run has not been made yet, so the table below is empty and the choice is provisional: until the numbers exist it rests on the predictability described under Consequences, not on measured quality. The corpus, the questions and the steps to repeat the run are in `docs/status.md`.

| Metric | Direct | Agentic |
|---|---|---|
| Hit rate | pending | pending |
| `context_precision` | pending | pending |
| `context_recall` | pending | pending |
| `faithfulness` | pending | pending |
| `answer_relevancy` | pending | pending |
| Avg. latency | pending | pending |
| Avg. input tokens | pending | pending |

> Pending: filled by the first run on the sample corpus described in `docs/status.md`. If the numbers favor agentic, this decision changes with them.

## Consequences

**Gains:**
- Every chat request makes the same calls (one to rewrite the query, one query embedding, one rerank and one to answer), not a variable, LLM-decided number of search round-trips: predictable latency and cost, which matters more for a personal tool used interactively than a marginal quality gain would.
- The choice is meant to rest on the measured comparison, not only on the simpler implementation, and it is reversible if the numbers, the corpus or the question shape favor agentic's real advantage (recovering from an insufficient first search).

**Costs / accepted limitations:**
- Until the run on the sample corpus is made, the quality side of the trade-off is unmeasured.
- The corpus is small, nine documents and about forty chunks, so a single search already returns a large share of it, and only three of the 30 questions need two documents. Whatever the run finds describes a small, well-structured corpus; it cannot show that agentic retrieval never helps on a larger or messier one.
- The agentic code path (`rag/chat/agentic.py`, `LLMProvider.stream_tools()`) is built, tested, and kept in the codebase but not exposed in the app UI: live code with no caller from the product surface, an unusual state deliberately accepted here rather than deleted.

**Migration trigger:** real multi-hop questions showing up in practice (a first search that's genuinely insufficient and needs a follow-up search to answer correctly), or a UI decision to offer agentic retrieval as an opt-in, slower-but-more-thorough mode. Both are additive, not a redesign, since the code already exists and shares its contract with the direct path.
