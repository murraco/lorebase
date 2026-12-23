import shutil
from pathlib import Path
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from ingestion.models import Chunk
from rag.embeddings.service import embed_pending_chunks
from rag.evaluation.corpus import (
    SOURCE_NAME,
    corpus_paths,
    default_repo_root,
    resolve_workspace,
)
from sources.connectors.base import ConnectorConfigError, ConnectorConnectionError
from sources.locking import sync_lock
from sources.models import Source
from sources.sync import sync_source_with_tracking

# Written into the folder this command fills, so a later run knows it may
# empty it and an unrelated folder passed by mistake is left alone.
_MARKER = ".lorebase-eval-corpus"


class Command(BaseCommand):
    help = (
        "Copy Lorebase's own README, ADRs and MCP guide into one folder, index that folder as a "
        "local source and embed its chunks: the corpus the evaluation golden set is written for."
    )

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument(
            "--workspace",
            type=str,
            default=None,
            help="Workspace id to load the corpus into. Required unless exactly one exists.",
        )
        parser.add_argument(
            "--repo-root",
            type=Path,
            default=None,
            help="Checkout to read the documents from (default: the folder above backend/).",
        )
        parser.add_argument(
            "--target",
            type=Path,
            default=None,
            help="Folder to copy the documents into (default: eval-corpus/ under MEDIA_ROOT).",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        workspace = resolve_workspace(options["workspace"])
        repo_root = (options["repo_root"] or default_repo_root()).resolve()
        target = (options["target"] or Path(settings.MEDIA_ROOT) / "eval-corpus").resolve()

        paths = corpus_paths(repo_root)
        if not any(path == "README.md" for path in paths) or len(paths) < 2:
            raise CommandError(
                f"No Lorebase documents found under {repo_root}. Run this from a checkout "
                "(the Docker image holds only backend/) or pass --repo-root."
            )

        self._fill(target, repo_root, paths)

        source, _ = Source.objects.update_or_create(
            workspace=workspace,
            name=SOURCE_NAME,
            defaults={"type": Source.SourceType.LOCAL_FOLDER, "config": {"path": str(target)}},
        )
        with sync_lock(source.id) as acquired:
            if not acquired:
                raise CommandError(f"A sync is already running for {source.name}")
            try:
                run = sync_source_with_tracking(source)
            except (ConnectorConfigError, ConnectorConnectionError) as exc:
                raise CommandError(str(exc)) from exc

        embedded = embed_pending_chunks()
        chunks = Chunk.objects.filter(document__source=source, document__deleted=False)
        self.stdout.write(
            self.style.SUCCESS(
                f"{source.name}: {len(paths)} files copied to {target}; "
                f"{run.added} added, {run.updated} updated, {run.deleted} deleted; "
                f"{chunks.count()} chunks, {embedded} embedded now."
            )
        )

    def _fill(self, target: Path, repo_root: Path, paths: list[str]) -> None:
        if target.exists():
            if not (target / _MARKER).exists() and any(target.iterdir()):
                raise CommandError(
                    f"{target} is not empty and was not made by this command: "
                    "pick another --target."
                )
            shutil.rmtree(target)
        target.mkdir(parents=True)
        (target / _MARKER).write_text("")
        for relative in paths:
            destination = target / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(repo_root / relative, destination)
