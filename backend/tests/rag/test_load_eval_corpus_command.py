from io import StringIO
from pathlib import Path

import pytest
from django.core.management import CommandError, call_command

from core.factories import WorkspaceFactory
from ingestion.models import Chunk
from rag.evaluation.corpus import corpus_paths
from sources.models import Document, Source

pytestmark = pytest.mark.django_db


def _write(root: Path, relative: str, text: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


@pytest.fixture
def repo(tmp_path) -> Path:
    root = tmp_path / "repo"
    _write(root, "README.md", "# Readme\n\nWhat this is.\n")
    _write(root, "docs/adr/0001-first.md", "# ADR 0001\n\n## Decision\n\nUse a thing.\n")
    _write(root, "docs/adr/0002-second.md", "# ADR 0002\n\n## Decision\n\nUse another.\n")
    _write(root, "docs/mcp-server.md", "# MCP server\n\nThree tools.\n")
    # Present in the checkout, but not part of the corpus.
    _write(root, "docs/status.md", "# Status\n")
    _write(root, "frontend/README.md", "# Frontend\n")
    _write(root, "CLAUDE.md", "# Instructions\n")
    return root


def _load(workspace, repo, target, *args) -> str:
    out = StringIO()
    call_command(
        "load_eval_corpus",
        "--workspace",
        str(workspace.id),
        "--repo-root",
        str(repo),
        "--target",
        str(target),
        *args,
        stdout=out,
    )
    return out.getvalue()


def test_corpus_is_the_readme_the_adrs_and_the_mcp_guide(repo) -> None:
    assert corpus_paths(repo) == [
        "README.md",
        "docs/adr/0001-first.md",
        "docs/adr/0002-second.md",
        "docs/mcp-server.md",
    ]


def test_loads_exactly_the_corpus_with_repo_relative_paths(repo, tmp_path) -> None:
    workspace = WorkspaceFactory()
    target = tmp_path / "corpus"

    output = _load(workspace, repo, target)

    assert "4 files copied" in output
    paths = sorted(
        Document.objects.filter(source__workspace=workspace).values_list("path", flat=True)
    )
    assert paths == [
        "README.md",
        "docs/adr/0001-first.md",
        "docs/adr/0002-second.md",
        "docs/mcp-server.md",
    ]
    source = Source.objects.get(workspace=workspace)
    assert source.type == Source.SourceType.LOCAL_FOLDER
    assert source.config == {"path": str(target.resolve())}
    chunks = Chunk.objects.filter(document__source=source)
    assert chunks.exists()
    assert not chunks.filter(embedding__isnull=True).exists()


def test_running_it_again_changes_nothing_and_follows_edits(repo, tmp_path) -> None:
    workspace = WorkspaceFactory()
    target = tmp_path / "corpus"
    _load(workspace, repo, target)

    again = _load(workspace, repo, target)
    assert "0 added, 0 updated, 0 deleted" in again

    _write(repo, "docs/mcp-server.md", "# MCP server\n\nFour tools now.\n")
    (repo / "docs/adr/0002-second.md").unlink()
    edited = _load(workspace, repo, target)

    assert "0 added, 1 updated, 1 deleted" in edited
    assert Source.objects.filter(workspace=workspace).count() == 1
    assert not (target / "docs/adr/0002-second.md").exists()


def test_refuses_a_target_folder_it_did_not_create(repo, tmp_path) -> None:
    workspace = WorkspaceFactory()
    target = tmp_path / "somebody-elses-notes"
    _write(target, "important.md", "do not delete")

    with pytest.raises(CommandError, match="not empty"):
        _load(workspace, repo, target)

    assert (target / "important.md").read_text() == "do not delete"


def test_says_what_to_do_when_the_documents_are_not_there(tmp_path) -> None:
    workspace = WorkspaceFactory()
    empty = tmp_path / "empty"
    empty.mkdir()

    with pytest.raises(CommandError, match="--repo-root"):
        _load(workspace, empty, tmp_path / "corpus")
