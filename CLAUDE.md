# Lorebase

Lorebase is a self-hosted RAG app: it indexes Markdown notes, text files, PDFs and GitHub repositories, retrieves with PostgreSQL full-text search plus pgvector embeddings fused by Reciprocal Rank Fusion and reranked by a cross-encoder, and has Claude answer from the top five chunks only. The server checks every citation against the chunks that were actually retrieved. It ships a Django REST API, an Angular app, an MCP server that exposes the same retrieval, and an evaluation harness (RAGAS). What is built, measured and missing is in `docs/status.md`; design decisions are in `docs/adr/`.

## Commands

Run from the repository root unless a folder is given.

```bash
cp infra/.env.example infra/.env          # set ANTHROPIC_API_KEY to get answers, and LOREBASE_ADMIN_* for a first user
docker compose -f infra/docker-compose.yml up --build
```

Ports: app 8080, Django (admin, API, `/api/schema/swagger-ui/`) 8000, MCP server 8001 (`/mcp`), Postgres 5434, Redis 6379. The backend container applies migrations and runs `manage.py bootstrap_workspace` on every start. The production stack is `infra/docker-compose.prod.yml` (project `lorebase-prod`, env file `infra/.env.prod`).

Backend, from `backend/` (uv, Python 3.13):

```bash
uv sync --locked
make lint          # ruff check + mypy
make format        # ruff format + ruff check --fix
make test          # pytest (coverage is on by default)
make migrate       # makemigrations, run (runserver) and shell have targets too
uv run pytest tests/rag/test_chat_service.py -k citation   # one file or test
```

Management commands: `sync_source <source-id>`, `ask "<question>" [--workspace <id>]`, `load_eval_corpus` (the README, ADRs and MCP guide as a source), `evaluate [--strategy direct|agentic] [--limit N] [--output report.json]`, `create_mcp_api_key --membership <id> --name <label>`, `run_mcp_server`, `bootstrap_workspace`.

Frontend, from `frontend/` (Node version in `.nvmrc`):

```bash
npm ci
npm start                # ng serve
npm run lint
npm test                 # ng test (Vitest)
npm run build
npm run generate:api     # rewrites src/app/core/api/schema.d.ts from the backend schema
```

## Architecture

```text
backend/            Django project, managed with uv
  config/           settings/ (base, dev, test, prod), urls, celery, logging, telemetry
  core/             User, Workspace, Membership, ApiKey, auth views, rate limiting, system status
  sources/          Source, Document, SyncRun; connectors/ (local folder, GitHub); sync and locking
  ingestion/        Chunk model; parsers/ (Markdown, PDF); chunking/ (by heading); pipeline
  rag/              embeddings/, reranking/, retrieval/, llm/, chat/ (rewriting, service, agentic,
                    streaming), evaluation/ (golden set, reports), Conversation, Message, Citation
  analytics/        Feedback and dashboard metrics
  mcp_server/       search_knowledge, get_document, list_sources; API-key auth
  tests/            mirrors the app layout
frontend/           Angular, standalone components and signals
  src/app/core/     API client, auth, chat, sources, conversations, analytics, theme
  src/app/features/ chat, corpus, panel, login, shell
infra/              Compose files (dev and prod), .env examples, postgres init, backup and restore
docs/               status.md, setup.md, mcp-server.md, adr/
```

A chat turn: `rag/chat/service.py` rewrites the query, calls `get_retriever()` (`rag/retrieval/factory.py`), builds the prompt from the retrieved chunks, forces a `provide_answer` tool call whose text carries `[n]` markers, keeps only the numbers of notes it handed out (`rag/chat/citations.py`), and saves the message with its citations.

Rules the code relies on:

- Embeddings, rerankers, LLMs and connectors sit behind abstract interfaces with factories. Tests run on the fake providers (`config/settings/test.py`); never make a test call a real API.
- Retrievers share one `search()` signature and are traced with `@traced_search`. `DateAwareRetriever` and `RerankingRetriever` wrap another retriever; compose new behavior the same way in `rag/retrieval/factory.py`.
- `Chunk.content` is an exact slice of the source file so that `start_line` and `end_line` stay correct. Use `content_with_heading` for embeddings and prompts.
- `EMBEDDING_DIMENSIONS` is fixed when the vector column is created; changing it needs a migration and a full re-embed.
- `frontend/src/app/core/api/schema.d.ts` is generated. Change the API, then run `npm run generate:api`.
- Settings and secrets come from environment variables; `infra/.env.example` lists every variable. Never commit a `.env` file.

## Conventions

- Code, identifiers, comments and documentation are in English. Comments and documentation describe the thing itself; they do not refer to planning stages or numbered phases.
- Python: ruff (line length 100) and mypy; migrations and `tests/` are excluded from mypy.
- TypeScript: ESLint (`npm run lint`) and Prettier (`frontend/.prettierrc`).
- Diagrams in docs are Mermaid, never ASCII art. Prose in Markdown is not hard-wrapped.

Commits:

- **Title only, no body.** One line in the imperative mood (`Add X`, `Fix Y`, not `Added` or `Adding`), starting with a capital letter, with no trailing period and at most 72 characters. Anything longer to say belongs in code comments or the docs.
- **No Conventional Commits prefixes** (`feat:`, `chore:`, `fix:`) and no web-editor titles such as "Update README.md".
- **No planning vocabulary.** A title never mentions stages, phases or numbered steps, in any language. Describe the actual change instead (for example "Add the GitHub connector").
- One logical change per commit: if a change touches several unrelated concerns, split it.
- **Never run `git commit` yourself.** Hand over ready-to-run commands and wait for them to be run by hand. Never add a Claude or other AI co-authorship trailer.

## How to verify a change

Run what the change touches; CI (`.github/workflows/ci.yml`) runs all of it.

- Backend: `make lint`, then `uv run ruff format --check .` (CI runs it and `make lint` does not), then `make test`. Tests need PostgreSQL with the pgvector extension (also enabled on `template1`, as `infra/postgres/init.sql` does) and Redis. After `cp infra/.env.example infra/.env` and `cp infra/.env.example backend/.env`, `docker compose -f infra/docker-compose.yml up -d db redis` starts them and the default `DATABASE_URL` reaches Postgres on port 5434.
- Frontend: `npm run lint`, `npm test`, `npm run build`.
- A model change needs a migration (`make makemigrations`) and a test. An API change needs `npm run generate:api` and the regenerated `schema.d.ts` in the same change.
- Any question used to exercise the chat or retrieval system (test bodies, `manage.py ask`, shell checks, the golden set) is written in English, even though notes may mix English and Spanish. Cross-lingual retrieval is expected; it is why the local reranker is multilingual.
- Retrieval or chunking changes are compared with `manage.py evaluate --output <file>` against the numbers in "What was measured" of `docs/status.md`, not judged by eye. It calls real APIs and costs money, so run it only when asked.
- Verify against the code and `git log`, not memory or old notes. Never present a benchmark number or a "best practice" without a basis; if something is an inference, say so.
