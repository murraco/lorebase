# Status

What Lorebase does today, what was measured and how, what it does not do yet, and what comes next. Paths are relative to the repository root. Last reviewed against the code in December 2026.

## What is built

### Data model

- `Workspace` owns sources and conversations. `Membership` links a user to a workspace with a role (owner or member); every query, API key and MCP call is scoped through it (`backend/core/models.py`).
- `Source` has many `Document`s, which have many `Chunk`s. `Conversation` has many `Message`s, and an answer's `Citation`s point at chunks and store the rank and score they had at retrieval (`Source`, `Document` and `SyncRun` in `backend/sources/models.py`, `Chunk` in `backend/ingestion/models.py`, the rest in `backend/rag/models.py`).
- `Feedback` is one row per message (`backend/analytics/models.py`), `SyncRun` one row per sync attempt, `ApiKey` one row per MCP key.

### Sources and sync

- **Local folder** (`backend/sources/connectors/local_folder.py`): recursive `.md`, `.txt` and `.pdf`. Files over `MAX_DOCUMENT_SIZE_BYTES` (10 MB) are skipped and logged. The configured path must be a folder, not a single file.
- **GitHub** (`backend/sources/connectors/github.py`): `.md` and `.markdown` files from one or more `owner/name` repositories, with optional `branch` and `path_prefixes`. Change detection uses git's blob SHA. The token is optional; without one GitHub allows 60 requests per hour.
- **Sync** (`backend/sources/sync.py`, `backend/sources/tasks.py`): reconciles by content hash, so an unchanged source writes nothing. A file that disappears is marked deleted and its chunks are purged. Identical content under two paths of the same source is chunked and embedded once. One sync per source at a time, cancellable, three retries with backoff, history kept in `SyncRun`. A source can be disabled without re-indexing it.
- Sources are created from the app (folder picker or GitHub repositories), the REST API or the Django admin.

### Indexing

- **Chunking** (`backend/ingestion/chunking/heading.py`): one chunk per Markdown heading section; sections over 400 tokens are split at paragraph boundaries and short ones under 40 tokens are merged into the next. PDFs are converted page by page to Markdown with pymupdf4llm and follow the same path. A source can set `section_boundary_pattern` for files without headings.
- Every chunk keeps its heading path and its start and end line, which is what lets a citation open at the exact passage.
- **Two indexes per chunk** (`backend/ingestion/models.py`): a generated `tsvector` column with a GIN index, and a 1024-dimension pgvector column with an HNSW cosine index.
- **Embeddings** (`backend/rag/embeddings/`): local `intfloat/multilingual-e5-large` by default, Voyage AI optional, a deterministic fake for tests. A Celery task backfills missing vectors and retries when the provider is unavailable.

### Retrieval and answers

- **Strategies** (`backend/rag/retrieval/factory.py`): `lexical`, `dense`, `hybrid` and `hybrid_reranked` (the default), chosen by `RETRIEVAL_STRATEGY`. The two single-index strategies exist to measure each half on its own.
- **Hybrid search** fuses the top 50 of each list with Reciprocal Rank Fusion (`k=60`). A cross-encoder (local `mmarco-mMiniLMv2`, or Voyage) reorders the candidates; if the reranker is unavailable the fused order is used.
- **Query rewriting** (`backend/rag/chat/rewriting.py`): one LLM call per turn resolves references to earlier messages and adds the ISO form of any date in the question. A wrapper (`backend/rag/retrieval/date_matching.py`) then forces up to three chunks that contain that ISO date.
- **Chat** (`backend/rag/chat/service.py`): the top five chunks go to Claude as numbered notes, and it must answer through a `provide_answer` tool call, writing `[n]` after each sentence that uses note n. The server keeps only the numbers of notes it handed out, renumbers them by retrieval rank and removes the rest from the text before saving the citations. The chat endpoint is limited to 20 requests per minute per user by default (`backend/core/ratelimit.py`).
- **Agentic variant** (`backend/rag/chat/agentic.py`): the model decides what to search, in up to five steps that are each a search or the answer; if it has not answered by then, one forced answer call ends the turn. It is reachable only through `manage.py evaluate --strategy agentic`, not from the app.

### App, API and MCP

- **API**: Django REST Framework with session cookies and CSRF (same origin behind Nginx), an OpenAPI schema from drf-spectacular, and a TypeScript client generated from it (`frontend/src/app/core/api/schema.d.ts`).
- **Angular app** (`frontend/src/app/features/`): login, chat with conversation history, a corpus browser (source, document, chunks), a panel, and dialogs for adding sources and checking system status.
- **Citations** in the chat: numbers inside the answer text, equal to the source chips under it. Selecting one opens the cited passage with the supporting sentences highlighted, in a side panel on a computer and a bottom sheet on a phone.
- **Feedback and metrics** (`backend/analytics/`, `backend/core/status.py`): thumbs up or down with a comment per answer. Each answer has a collapsed "Details" row with what was retrieved and cited, how long it took and, when the `LLM_COST_PER_MILLION_*` prices are set, what it cost. The panel shows documents, queries today, cost this month, latency p50 and p95, positive feedback rate, documents no answer has ever cited, chunks, how many are indexed, cites per answer and ungrounded answers.
- **MCP server** (`backend/mcp_server/`): `search_knowledge`, `get_document` and `list_sources` over Streamable HTTP at `:8001/mcp`. Each API key is stored as a SHA-256 hash and tied to a `Membership`, so it sees exactly one workspace (`manage.py create_mcp_api_key`).
- **Providers** sit behind small interfaces with a fake for tests: `EmbeddingProvider`, `Reranker`, `LLMProvider` (Anthropic) and `Connector`. Every setting is listed in `infra/.env.example`.
- **Tracing**: OpenTelemetry spans around every retriever and LLM call; nothing is exported unless `OTEL_EXPORTER_OTLP_ENDPOINT` is set.

### Operations and tests

- `manage.py bootstrap_workspace` creates the first user, workspace and membership from four variables in `infra/.env`, and the backend container runs it right after applying the migrations, on every start.
- A separate production Compose project (`infra/docker-compose.prod.yml`, own volumes), production settings with HTTPS redirect, HSTS and JSON logs, and backup and restore scripts (`infra/scripts/`).
- Backend tests live under `backend/tests`, one folder per app; frontend specs sit next to the pages and services they cover.
- CI (`.github/workflows/ci.yml`) runs `ruff check`, `ruff format --check`, `mypy` and `pytest` for the backend, and lint, test and build for the frontend. Dependabot checks monthly and groups minor and patch updates into one pull request per ecosystem; each major update gets its own.

## What was measured

One question: should the app search once (direct) or let the model decide what to search (agentic)? `manage.py evaluate` runs a 30-question golden set through either path and scores the answers with RAGAS, using the configured `LLM_MODEL` as judge.

- **Corpus.** Lorebase's own documents: the README, the seven ADRs and the MCP guide, nine files and about forty chunks. `manage.py load_eval_corpus` copies them into one folder, indexes it as a local source and embeds the chunks, so anyone with a checkout gets the same corpus (`backend/rag/evaluation/corpus.py` lists the files).
- **Questions.** `backend/rag/evaluation/golden_set.json`: 16 factual, 6 comparative, 5 "why" and 3 that need two documents. Every ADR and the MCP guide is the expected source of at least three. Each question has the documents it should be answered from, a reference answer written from their text and the passages that answer rests on; `backend/tests/rag/test_golden_set.py` fails when one of those passages is edited away.
- **Counting.** Latency and tokens cover the whole request in both paths: from the question arriving until the answer is ready to be saved, with every model call (the rewrite, each agentic step, the answer) and every search and rerank inside. The first search of a run is a warm-up outside the timing, so loading the local models is not charged to a question.
- **Report.** `--output` writes the scores, the per-question rows, the answer and judge models, the embedding and reranker settings and the SHA-256 of every indexed document, so a run says what it was run on.

Two runs of each path on 22 Dec 2026 with the default settings: `claude-haiku-4-5-20251001` answering and judging, the local embedding model and reranker. Each cell is the mean of the two runs, with the runs in parentheses. The four reports are in `backend/rag/evaluation/reports/`; the document hashes they record are from before these numbers were added to the README and this ADR.

| | Direct | Agentic |
|---|---|---|
| Hit rate | 0.97 (29/30, 29/30) | 0.98 (29/30, 30/30) |
| Context precision | 0.63 (0.63, 0.63) | 0.63 (0.62, 0.64) |
| Context recall | 0.90 (0.90, 0.90) | 0.96 (0.95, 0.97) |
| Faithfulness | 0.94 (0.93, 0.96) | 0.95 (0.94, 0.96) |
| Answer relevancy | 0.86 (0.86, 0.86) | 0.93 (0.93, 0.93) |
| Average latency | 3.6 s (3.7 s, 3.6 s) | 4.7 s (4.7 s, 4.7 s) |
| Average input tokens | 2,694 (2,694, 2,694) | 5,257 (5,330, 5,183) |

What the two runs show:

- Agentic answered two questions that direct could not, in both runs: which embedding model is the default, and what the backup scripts do not cover. Direct's one search returned README sections that do not hold the answer, so the hit-rate check counted them (right document, wrong section), and its answer said it could not find it, which RAGAS scores 0 for answer relevancy. Those two zeros are the whole answer relevancy gap.
- On the other 28 questions the scores match within the noise described below.
- Agentic used about twice the input tokens and 1.1 s more per answer on average, and varied more: up to 14,979 input tokens and 9.1 s on one question, where direct stayed under 3,300 tokens and 7.3 s.
- RAGAS returned no context precision for one agentic question in the first run and three in the second (`NaN` in the reports); the agentic means leave them out.

How to read these numbers:

- Hit rate is the share of questions whose expected documents all appear among the retrieved chunks (`backend/rag/management/commands/evaluate.py`, the `hit` expression). It checks the document, not the section, so a question that needs two documents counts only when both are retrieved.
- The judge is the same model family that writes the answers, which is known to favor its own output. With the default settings both are `claude-haiku-4-5-20251001`, and each report records the models it used.
- Run-to-run noise is large: differences of about 0.05 in a RAGAS score are not evidence.
- Agentic scores context metrics and hit rate over every chunk it fetched across searches, direct over exactly five.
- The corpus is small, so one search already returns a large share of it. The numbers say how the two paths compare here, not on a large corpus.

To repeat the run you need a checkout, Docker for Postgres and Redis, `uv` and an Anthropic API key. Every answer and every RAGAS judgment is a paid API call, so start with the two-question run:

```bash
cp infra/.env.example backend/.env        # new file for the host; set ANTHROPIC_API_KEY in it
docker compose -f infra/docker-compose.yml up -d db redis
cd backend
uv sync --locked
uv run python manage.py migrate
LOREBASE_ADMIN_USERNAME=evaluator LOREBASE_ADMIN_PASSWORD=change-me uv run python manage.py bootstrap_workspace
uv run python manage.py load_eval_corpus
uv run python manage.py evaluate --limit 2 --strategy direct
uv run python manage.py evaluate --strategy direct --output rag/evaluation/reports/direct.json
uv run python manage.py evaluate --strategy agentic --output rag/evaluation/reports/agentic.json
```

`load_eval_corpus` reads the README and the other documents from the checkout, so it does not work inside the backend container, which holds only `backend/`. Run it again after editing a document: it copies the files again and syncs the difference.

The decision these numbers tested, direct retrieval by default, and what follows from them are in `docs/adr/0005-direct-over-agentic-retrieval.md`.

## Known limitations

- **Citations check ids, not meaning.** A cited chunk is guaranteed to have been given to the model, not to support the claim (`docs/adr/0004-verified-citations-via-tool-use.md`).
- **No memory in the answer call.** Claude sees the retrieved chunks and the current question only; earlier turns reach it through the rewritten query (`backend/rag/chat/service.py`, docstring of `_ask`).
- **Streaming is cosmetic.** The whole answer is generated and validated first, then sent word by word as Server-Sent Events (`backend/rag/chat/streaming.py`).
- **Keyword search is English only.** The `tsvector` uses the `english` configuration and indexes the chunk text, not its heading path (`backend/ingestion/models.py`). Keyword search needs every query term to match, so a question that says "July 21" finds nothing in notes that store `2025-07-21`; the date wrapper exists for that case, but it recognizes ISO dates only and scans chunk text without an index.
- **Rewrite cost.** The rewrite call runs on every turn, including the first, and its tokens count in the answer's cost. Costs are recorded only when the `LLM_COST_PER_MILLION_*` variables are set.
- **Embedding failures are not absorbed.** If the embedding provider fails at query time, the dense half has no fallback and the chat answers 503 (`backend/rag/retrieval/dense.py`, `backend/rag/chat/views.py`).
- **MCP keys never expire** (`backend/mcp_server/auth.py` has no expiry check), and the MCP server has no rate limit.
- **The app uses the first workspace** of the signed-in user; there is no switcher (`frontend/src/app/core/auth/auth.service.ts`).
- **Connectors.** GitHub indexes Markdown only and makes one extra request per file for commit metadata. A local source cannot be a single file. A short trailing section stays a short chunk because merging goes forward only. Scanned PDFs are not read: there is no OCR.
- **Changing `section_boundary_pattern`** on an existing source does not re-chunk its documents; they are re-processed only when their content changes.
- **The folder picker** browses `MEDIA_ROOT`, so it also lists the app's own `storage/` folders (`backend/sources/filesystem.py`).
- **No guard against a `fake` provider in production.** Nothing warns when `DJANGO_DEBUG=False` and an embedding, reranker or LLM provider is set to `fake`.
- **Production.** The Compose file expects a TLS-terminating proxy in front of `frontend`; see "Running in production" in `docs/setup.md`.

## What is next

Candidates, in priority order. None is scheduled.

1. A fallback to the agentic loop when a direct answer finds nothing, measured with the same golden set: the change the evaluation points to.
2. The number of searches each agentic question made, recorded in the evaluation report next to the latency it explains (the report already names the models, the settings and the documents it ran on).
3. A language setting per document for keyword search, and the heading path included in the index.
4. Dates extracted when indexing, replacing the date handling in the rewrite call and the unindexed scan.
5. Expiry for MCP keys, a workspace switcher, and token-level streaming.
6. Specs for the source list and for the add-source, confirm and system-status dialogs.

Out of scope by design: per-document permissions, a public API with webhooks or an SDK, connectors for Notion, Confluence, Drive and Slack, other vector or search stores, OCR, voice, and fine-tuning.
