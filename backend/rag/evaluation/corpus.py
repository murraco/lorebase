from pathlib import Path

from django.conf import settings
from django.core.management.base import CommandError

from core.models import Workspace

# The documents the golden set is written against: Lorebase's own README, its
# architecture decisions and the MCP guide. Paths are relative to the repo root
# and stay the same inside the indexed folder, so a document's `path` in the
# database is the path written in the golden set.
CORPUS_PATTERNS = ("README.md", "docs/adr/*.md", "docs/mcp-server.md")

SOURCE_NAME = "Lorebase documents"


def default_repo_root() -> Path:
    return Path(settings.BASE_DIR).parent


def corpus_paths(repo_root: Path) -> list[str]:
    found = {
        path.relative_to(repo_root).as_posix()
        for pattern in CORPUS_PATTERNS
        for path in repo_root.glob(pattern)
        if path.is_file()
    }
    return sorted(found)


def resolve_workspace(workspace_id: str | None) -> Workspace:
    if workspace_id:
        try:
            return Workspace.objects.get(pk=workspace_id)
        except Workspace.DoesNotExist as exc:
            raise CommandError(f"No workspace with id {workspace_id}") from exc

    workspaces = list(Workspace.objects.all()[:2])
    if not workspaces:
        raise CommandError("No workspace exists yet.")
    if len(workspaces) > 1:
        raise CommandError("Multiple workspaces exist: pass --workspace <id> to pick one.")
    return workspaces[0]
