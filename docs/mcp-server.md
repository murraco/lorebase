# MCP server

Exposes Lorebase's retrieval as three MCP tools, so Claude Code can query your notes: `search_knowledge` (the top five chunks for a query, optionally limited to some sources or to notes updated after a date), `get_document` (a document's chunks in order) and `list_sources`. It runs as one more Docker Compose service (`mcp_server`) over Streamable HTTP, and each request is authenticated with an API key tied to one membership (steps 2 and 3). Other MCP clients that speak Streamable HTTP and can send an `Authorization` header can use the same URL and key; only Claude Code is documented here.

## 1. Start the service

It starts with the rest of the stack from the README's Quick start. To start it on its own:

```bash
docker compose -f infra/docker-compose.yml up -d mcp_server
```

It listens on `http://localhost:8001/mcp`.

## 2. Generate an API key

Each key is tied to a `Membership` (one user in one workspace), so it inherits exactly the same permissions that person already has there.

```bash
docker compose -f infra/docker-compose.yml exec backend \
  python manage.py create_mcp_api_key --membership <membership-id> --name "Claude Code"
```

Find your `membership-id` in the Django admin (`/admin/core/membership/`) or through the shell:

```bash
docker compose -f infra/docker-compose.yml exec backend python manage.py shell -c "
from core.models import Membership
for m in Membership.objects.select_related('user', 'workspace'):
    print(m.id, '-', m.user.username, '@', m.workspace.name)
"
```

**The key is shown only once.** Copy it before closing the terminal: only its hash is stored, so there's no way to recover it afterwards.

## 3. Configure Claude Code

```bash
claude mcp add --transport http lorebase http://localhost:8001/mcp \
  --header "Authorization: Bearer <the-key-you-generated>"
```

Confirm it connected:

```bash
claude mcp list
```

## 4. Notes

- `MCP_SERVER_URL` (in `infra/.env`) has to be the URL where the *client* reaches the server (`http://localhost:8001` in a local setup), not an internal Docker address. It is what gets published in the server's authentication metadata.
- A revoked or deleted key (`ApiKey.objects.filter(...).delete()`, or from the admin) stops authenticating on the next request, with no need to restart the service.
- Keys do not expire; delete one to revoke it.
- The first `search_knowledge` call in a freshly started process takes several seconds longer than usual: it loads the local embedding and reranking models into memory, which then stay cached for the rest of the process's life.
