# Lorebase

Self-hosted RAG over your notes, PDFs and GitHub repos, with answers that cite the exact passage

[![CI](https://github.com/murraco/lorebase/actions/workflows/ci.yml/badge.svg)](https://github.com/murraco/lorebase/actions/workflows/ci.yml)

Lorebase is a self-hosted RAG app. RAG (retrieval-augmented generation) means the app first searches your documents, then asks a language model to answer using only what it found. I built it in August 2026 to learn how these systems work end to end and how to measure them, directing Claude Code through the implementation.

<p align="center">
  <img src="docs/screenshots/answer-with-cited-passage.png" alt="The Lorebase chat with an answer to why it uses pgvector instead of a dedicated vector database: numbered citations inside the answer, three source chips under it, and the cited passage open in a panel on the right with the supporting sentences highlighted" width="820">
</p>
<p align="center"><sub>The answer text in this screenshot, citation markers included, was written by hand; the source chips, the renumbering of the citations and the highlighted sentences come from the app.</sub></p>

## Features

- Hybrid search: PostgreSQL full-text search and pgvector embeddings, merged by Reciprocal Rank Fusion and reranked by a cross-encoder.
- Answers cite as they go: a number after each sentence, the same numbers as the source chips under the answer. The server drops any number the model was not given.
- Select a number to open the cited passage with the sentences that back the claim highlighted: a side panel on a wide screen, a bottom sheet on a narrow one.
- Sources: a local folder (`.md`, `.txt`, `.pdf`) or GitHub repositories (`.md`). A re-sync only touches what changed.
- Under each answer, a collapsed "Details" row with what was retrieved and cited, how long it took and, when the `LLM_COST_PER_MILLION_*` prices are set, what it cost.
- A Panel page with query volume, cost, latency p50 and p95, feedback, and the documents no answer has ever cited.
- An MCP server, so Claude Code can search the same index ([setup](docs/mcp-server.md)).
- An evaluation harness: a 30-question golden set scored with RAGAS, run with `manage.py evaluate` ([what I measured](#what-i-measured)).
- A separate production Compose project with its own volumes, security headers, a per-user rate limit on chat, JSON logs, and backup and restore scripts ([docs/setup.md](docs/setup.md#running-in-production)).

## Stack

Python 3.13, Django and DRF, Celery and Redis, PostgreSQL 17 with pgvector, local `intfloat/multilingual-e5-large` embeddings and a multilingual cross-encoder reranker (or Voyage AI), Claude, Angular 22 with a client generated from the OpenAPI schema, OpenTelemetry, RAGAS, Docker Compose and Nginx. Dependencies are listed in [`backend/pyproject.toml`](backend/pyproject.toml) and [`frontend/package.json`](frontend/package.json).

## Architecture

A question becomes an answer in six steps:

1. **Sources are cut into chunks.** Each note, PDF or repo file is converted to Markdown and split at its headings, so a chunk is one section with its title path, like *Deploys › Rollbacks*.
2. **Every chunk is indexed twice.** Once by its words (PostgreSQL full-text search) and once by its meaning (an embedding vector in pgvector). Words catch exact names and error codes; meaning catches the same idea said differently.
3. **A question searches both indexes.** A model call first rewrites it into a standalone search query, so a follow-up like "and the other one?" can use the earlier messages. The two ranked lists are merged with Reciprocal Rank Fusion, which only looks at positions, so two scores on different scales never have to be compared.
4. **A reranker reads the best candidates.** A cross-encoder scores each question and chunk pair together and keeps the top five.
5. **Claude answers from those five chunks only.** They reach it as numbered notes, and it writes the number in brackets after each sentence that uses one, through a tool call.
6. **The server checks every citation.** A number that is not one of the five notes is removed before the answer is saved, and the rest are renumbered by retrieval rank. A citation therefore always points to text the model was really given, and the number in the answer matches the chip under it. The sentences highlighted in each passage are picked by word overlap with the claim, with no extra model call.

```mermaid
flowchart TB
    subgraph SRC["Sources"]
        local["Local folder<br>.md, .txt, .pdf"]
        gh["GitHub repo<br>.md files"]
    end

    parse["Parse to<br>Markdown"]
    chunk["Chunk by<br>heading"]
    parse --> chunk

    store[("Chunk table<br>vector + FTS")]

    subgraph RET["HybridRetriever"]
        direction TB
        lex["Lexical<br>Postgres FTS"]
        dense["Dense<br>pgvector cosine"]
        rrf["Reciprocal<br>rank fusion"]
        rerank["Cross-encoder<br>rerank"]
        lex --> rrf
        dense --> rrf
        rrf --> rerank
    end

    llm["Lorebase chat<br>LLM, tool use"]
    verify["Citation check<br>against chunks"]
    llm --> verify

    local --> parse
    gh --> parse
    chunk --> store
    store -->|indexed by| lex
    store -->|indexed by| dense

    rerank -->|"wrapped in an LLM,<br>citations checked"| llm
    rerank -->|"same retrieval,<br>no LLM in the loop"| mcp["MCP tool<br>response"]

    verify --> spa["Angular SPA"]
    mcp --> claude["Claude Code"]
```

The same retriever feeds two consumers. Lorebase's own chat wraps it in an LLM call and checks the citations; the MCP server returns the raw results to an external agent, which decides what to do with them. Sources, embedding models, rerankers and the LLM sit behind small interfaces (`Connector`, `EmbeddingProvider`, `Reranker`, `Retriever`, `LLMProvider`), so a new source type or provider is a new class, not a redesign.

## Key design decisions

Each one has its record in [`docs/adr`](docs/adr):

- **[pgvector instead of a dedicated vector database](docs/adr/0001-pgvector-over-qdrant.md)**: one database, consistent with the rest of the data, at a scale where a separate vector store adds nothing.
- **[PostgreSQL full-text search instead of OpenSearch](docs/adr/0002-postgres-fts-over-opensearch.md)**: the keyword half of hybrid search, built for real from the first version.
- **[Local filesystem storage instead of S3](docs/adr/0003-filesystem-storage-over-s3.md)**: Django's storage API, so moving to S3-compatible storage is a settings change.
- **[Citations checked by the server](docs/adr/0004-verified-citations-via-tool-use.md)**: the model cites with numbers in its text, and any number it was not given is dropped.
- **[Direct retrieval over agentic retrieval](docs/adr/0005-direct-over-agentic-retrieval.md)**: one search per question, with the agentic loop kept in the code for comparison ([what I measured](#what-i-measured)).
- **[Reciprocal Rank Fusion over weighted scores](docs/adr/0006-reciprocal-rank-fusion.md)**: merges the two rankings by position, with no scores to normalize or weights to tune.
- **[Session cookies instead of JWT](docs/adr/0007-session-auth-over-jwt.md)**: the app and the API share one origin behind Nginx; the MCP server, a separate client, uses API keys.

## What I measured

Should the app search once (direct), or let the model decide what to search, possibly several times (agentic)? `manage.py evaluate` runs a 30-question golden set through either path and scores the answers with RAGAS and a plain hit-rate check. The corpus is Lorebase's own README, ADRs and MCP guide: nine files that anyone with a checkout can load with `manage.py load_eval_corpus`. Latency and tokens are counted for the whole request in both paths, every model call and search included, and each report records the models, settings and document hashes it ran on.

Two runs of each path on 22 Dec 2026, averaged, with Claude Haiku 4.5 answering and judging:

| | Direct | Agentic |
|---|---|---|
| Hit rate | 0.97 | 0.98 |
| Context precision | 0.63 | 0.63 |
| Context recall | 0.90 | 0.96 |
| Faithfulness | 0.94 | 0.95 |
| Answer relevancy | 0.86 | 0.93 |
| Average latency | 3.6 s | 4.7 s |
| Average input tokens | 2,694 | 5,257 |

Agentic answered two questions that direct could not. In both runs, direct's single search brought back README sections without the answer (which embedding model is the default, and what the backup scripts leave out), and its answer said it could not find it instead of guessing. On the other 28 questions the two paths scored the same within run-to-run noise. Agentic used about twice the input tokens and a second more per answer, and it varied more: up to 15,000 input tokens on one question, while direct stayed under 3,300.

The app keeps direct retrieval, which costs the same on every question and says when it finds nothing. The change these numbers point to is narrower than switching: run the agentic loop only after an answer like those two ([ADR 0005](docs/adr/0005-direct-over-agentic-retrieval.md)). [`docs/status.md`](docs/status.md#what-was-measured) has the method, each run's numbers and the commands to repeat it, and the four reports are in [`backend/rag/evaluation/reports/`](backend/rag/evaluation/reports/).

## File structure

```text
lorebase/
├── .github/               # CI workflow and Dependabot configuration
├── backend/               # Django project, managed with uv
│   ├── config/            # settings, urls, Celery, ASGI and WSGI, logging, telemetry
│   ├── core/              # User, Workspace, Membership, ApiKey, auth, rate limiting
│   ├── sources/           # Source, Document, connectors (local folder, GitHub), sync
│   ├── ingestion/         # Chunk, parsers, chunking by heading, pipeline
│   ├── rag/               # embeddings, reranking, retrieval, llm, chat, evaluation
│   ├── analytics/         # Feedback and the Panel's metrics
│   ├── mcp_server/        # MCP tools: search_knowledge, get_document, list_sources
│   └── tests/             # One folder per app
├── frontend/              # Angular app (standalone components and signals)
│   └── src/app/
│       ├── core/          # API client, auth, chat, citations, sources, conversations
│       └── features/      # Pages: chat, corpus, panel, login, shell
├── infra/                 # Compose files (dev and prod), .env examples, backup and restore scripts
├── docs/                  # status.md, setup.md, mcp-server.md, adr/, screenshots/
├── CLAUDE.md              # Commands and conventions for Claude Code
├── LICENSE                # MIT License
└── README.md              # This file
```

## Quick start

You need Docker with Compose. An Anthropic API key is needed to ask questions; indexing works without one. Every command runs from the repository root.

1. Clone and configure.

   ```bash
   git clone https://github.com/murraco/lorebase && cd lorebase
   cp infra/.env.example infra/.env
   ```

   Open `infra/.env` and set `ANTHROPIC_API_KEY`. To index a folder of notes, also uncomment `LOREBASE_NOTES_DIR` and point it at an absolute path on your machine; it is mounted read-only into the backend and worker containers.

2. Choose the first user: add these lines to `infra/.env`. They are read once, to create the first user and workspace; leave them as they are for a local try-out.

   ```bash
   LOREBASE_ADMIN_USERNAME=admin
   LOREBASE_ADMIN_PASSWORD=change-me
   LOREBASE_ADMIN_EMAIL=admin@example.com
   LOREBASE_WORKSPACE_NAME=My notes
   ```

3. Start the stack.

   ```bash
   docker compose -f infra/docker-compose.yml up --build -d
   ```

   The first build takes a few minutes. The local embedding model downloads the first time you index, and the reranker on the first question (about 2.5 GB in total). Before it starts, the backend applies the migrations and creates the user and workspace from step 2.

4. Open [http://localhost:8080](http://localhost:8080) and sign in with the username and password from step 2. Use **+** next to Sources to add a local folder or GitHub repositories, wait for the sync to finish, then ask a question.

To run the bootstrap again by hand:

```bash
docker compose -f infra/docker-compose.yml exec backend python manage.py bootstrap_workspace
```

After editing `infra/.env`, run the `up -d` command again: `docker compose restart` does not re-read it. Every setting is documented in [`infra/.env.example`](infra/.env.example); [`docs/setup.md`](docs/setup.md) covers the main ones and running in production.

## Configuration

Every variable is documented in [`infra/.env.example`](infra/.env.example), which works as a config when copied. The ones to know first:

| Variable | Purpose | Default |
|---|---|---|
| `ANTHROPIC_API_KEY` | Answers questions; not needed to index or search | none |
| `LOREBASE_NOTES_DIR` | Host folder mounted read-only so the source picker can browse it | unset |
| `GITHUB_TOKEN` | Raises the rate limit of the GitHub connector | unset (60 requests per hour) |
| `EMBEDDING_PROVIDER`, `RERANK_PROVIDER` | `local` (in-process models) or `voyage` (Voyage AI) | `local` |
| `LLM_MODEL` | The model that answers | `claude-haiku-4-5-20251001` |
| `RETRIEVAL_STRATEGY` | `lexical`, `dense`, `hybrid` or `hybrid_reranked` | `hybrid_reranked` |
| `CHAT_RATE_LIMIT_PER_MINUTE` | Per-user cap on the chat endpoint | `20` |

[`docs/setup.md`](docs/setup.md) explains the rest, the first user, MCP and running in production.

## Testing

The backend tests need PostgreSQL with pgvector and Redis, which the dev Compose file provides. They run with Python 3.13 and [uv](https://docs.astral.sh/uv/):

```bash
cp infra/.env.example backend/.env
docker compose -f infra/docker-compose.yml up -d db redis
cd backend
uv sync --locked
make test                      # pytest, with coverage
make lint                      # ruff check and mypy
uv run ruff format --check .
```

The frontend uses the Node version in [`frontend/.nvmrc`](frontend/.nvmrc):

```bash
cd frontend
npm ci
npm test
npm run lint
npm run build
```

CI runs the same checks on every push to `main` and every pull request. The evaluation needs a migrated database, a first user and an Anthropic API key, and every answer it scores is a paid call; the full steps are in [`docs/status.md`](docs/status.md#what-was-measured). Start with two questions:

```bash
cd backend
uv run python manage.py load_eval_corpus
uv run python manage.py evaluate --strategy direct --limit 2
```

## Contribution

- Report issues
- Open a pull request with improvements
- Spread the word

## License

Released under the [MIT License](LICENSE).

## Support

Questions or problems? [Open an issue](https://github.com/murraco/lorebase/issues).
