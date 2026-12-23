# Setup

How to configure Lorebase, use it, and run it in production. To start it for development, follow the [Quick start](../README.md#quick-start) in the README.

## Configuration

Every variable Lorebase reads is documented in [`infra/.env.example`](../infra/.env.example), which can be copied as a working config. The ones worth knowing about going in:

| Variable | Purpose | Default |
|---|---|---|
| `ANTHROPIC_API_KEY` | Required to answer questions. Not needed to index or search, only to generate an answer. | none |
| `LOREBASE_NOTES_DIR` | Host folder bind-mounted into the container so the source picker can browse it. | unset: nothing to browse until set |
| `GITHUB_TOKEN` | Personal access token for the GitHub connector. | unset: public repos still work, at GitHub's much lower unauthenticated rate limit |
| `EMBEDDING_PROVIDER` / `RERANK_PROVIDER` | `local` (in-process models, no API key or rate limit) or `voyage` (Voyage AI's API). | `local` |
| `VOYAGE_API_KEY` | Only needed if either provider above is set to `voyage`. | none |
| `LLM_PROVIDER` / `LLM_MODEL` | Which LLM answers chat questions. | `anthropic` / `claude-haiku-4-5-20251001` |
| `RETRIEVAL_STRATEGY` | `lexical`, `dense`, `hybrid`, or `hybrid_reranked`. Mainly for comparing strategies, not something you need to change. | `hybrid_reranked` |
| `CHAT_RATE_LIMIT_PER_MINUTE` | Per-user cap on the chat endpoint, the one that costs money. | `20` |
| `MCP_SERVER_URL` | The URL a client (Claude Code) reaches the MCP server at, not an internal Docker address. | `http://localhost:8001` |
| `OTEL_EXPORTER_OTLP_ENDPOINT` / `OTEL_EXPORTER_OTLP_HEADERS` | Send traces to an OpenTelemetry backend (for example Langfuse Cloud). | unset: spans are created but never exported |

## First user and workspace

The backend applies the migrations and then runs `manage.py bootstrap_workspace` every time it starts. The command reads four variables from `infra/.env`:

| Variable | Purpose |
|---|---|
| `LOREBASE_ADMIN_USERNAME` | The first user. With this unset the command does nothing. |
| `LOREBASE_ADMIN_PASSWORD` | Its password. Keep `$` out of it: Docker Compose reads `$` as the start of a variable reference. |
| `LOREBASE_ADMIN_EMAIL` | Its email address. |
| `LOREBASE_WORKSPACE_NAME` | The workspace it owns. Defaults to "My notes". |

It creates the user as a superuser (so the Django admin at `http://localhost:8000/admin/` works), the workspace, and an owner membership. It is safe to leave on: a user that already has a workspace is left alone, and an existing user's password is never reset. After the first start you can delete `LOREBASE_ADMIN_PASSWORD` from the file. To add more users or workspaces, use the Django admin.

## Usage

1. **Add a source.** Click **+** next to Sources in the sidebar, choose Local folder (browse the mounted `LOREBASE_NOTES_DIR`) or GitHub repo (`owner/name`, one or more), and watch its row in the sidebar read "Syncing…" and then "Indexing" with a percentage until the label disappears.
2. **Ask a question.** The answer carries numbers inside its text, equal to the source chips under it. Select one to open the cited passage with the supporting sentences highlighted. Under the answer, "Details" shows what was retrieved and cited, how long it took and, when the `LLM_COST_PER_MILLION_*` prices are set, what it cost.
3. **Give feedback.** Thumbs up or down with an optional comment on any answer. It feeds the Panel's positive-feedback rate.
4. **Check the Panel** for document and chunk counts, queries today, cost this month, latency percentiles, how many answers cited nothing, and documents that no answer has ever cited. It reports real usage, not configuration.
5. **Connect Claude Code over MCP** to query the same notes from outside the app. [`mcp-server.md`](mcp-server.md) covers generating an API key and configuring the client.

## Running in production

```bash
cp infra/.env.prod.example infra/.env.prod   # fill in real secrets
docker compose -f infra/docker-compose.prod.yml --env-file infra/.env.prod up --build -d
```

This is a separate, explicitly named Compose project (`lorebase-prod`, with its own `pgdata_prod` and `redisdata_prod` volumes), so it can never collide with the dev stack even when both run on the same host. It bakes the app into the image (no source bind mounts), applies migrations when the backend starts, runs the backend under `uvicorn` with production security headers (HTTPS redirect, HSTS for one day, `X-Content-Type-Options`), rate-limits the chat endpoint per user, and logs structured JSON.

### TLS

Production settings redirect every plain HTTP request to HTTPS (`SECURE_SSL_REDIRECT`) and mark the session and CSRF cookies `Secure`. The Compose file publishes only port 80 on `frontend` and port 8001 on `mcp_server`, and neither serves TLS, so you have to terminate TLS in front of them:

- Put a reverse proxy or load balancer on port 443 that forwards to port 80 of the `frontend` service and sends `X-Forwarded-Proto: https`. The frontend's Nginx passes that header on to Django (`frontend/nginx.conf`), which is how Django knows the request was secure. Without a proxy every request is redirected to an HTTPS address that nothing serves.
- Django trusts that header as it arrives, so keep port 80 reachable only through the proxy (firewall it, or publish it on a private address).
- Set `DJANGO_ALLOWED_HOSTS` to the public domain and `MCP_SERVER_URL` to the URL your MCP client uses. The MCP endpoint carries a bearer key, so serve it over TLS through the same proxy.

### What the production stack does not keep

Only the database and Redis have volumes. The folder picker's notes mount is a dev-only bind mount, so to index a local folder in production, add a read-only volume for it to the `backend` and `worker` services (copy the `LOREBASE_NOTES_DIR` line of `infra/docker-compose.yml`); a GitHub source needs nothing. The embedding and reranking models are cached inside the container, so recreating `backend`, `worker` or `mcp_server` downloads them again, and PDF originals cached under `storage/` are lost with the container (their text stays in the database, so answers and citations keep working).

### Backup and restore

Back up and restore the database, pgvector embeddings included (`pg_dump` handles the `vector` type like any other extension type), with:

```bash
COMPOSE_FILE=docker-compose.prod.yml ENV_FILE=.env.prod infra/scripts/backup.sh
COMPOSE_FILE=docker-compose.prod.yml ENV_FILE=.env.prod infra/scripts/restore.sh <dump-file>
```

`backup.sh` writes to `infra/backups/` unless given a path; that folder is git-ignored because a dump holds your notes. `restore.sh` is destructive on purpose: it makes the target database identical to the dump, and asks for confirmation first. The dump covers the database only, not the cached PDF originals.

## Troubleshooting

- `docker compose restart` does not re-read `infra/.env`. Run `docker compose -f infra/docker-compose.yml up -d` again so the containers are recreated with the new values.
- A 502 from the app right after the `backend` container was recreated means Nginx still points at its old address. Run `docker compose -f infra/docker-compose.yml restart frontend`.
