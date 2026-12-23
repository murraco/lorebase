import json
from io import StringIO
from unittest.mock import Mock, patch

import pandas as pd
import pytest
from django.core.management import CommandError, call_command

from core.factories import UserFactory, WorkspaceFactory
from ingestion.factories import ChunkFactory
from rag.models import Conversation
from rag.retrieval.base import RetrievalResult
from sources.factories import DocumentFactory

pytestmark = pytest.mark.django_db

_COMMAND = "rag.management.commands.evaluate"


def _write_golden_set(tmp_path, entries):
    path = tmp_path / "golden_set.json"
    path.write_text(json.dumps(entries))
    return path


def _entry(question="q", documents=("docs/a.md",), **extra):
    return {
        "question": question,
        "expected_document": list(documents),
        "reference_answer": "ref",
        **extra,
    }


def _fake_scores(n: int) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "user_input": [f"q{i}" for i in range(n)],
            "retrieved_contexts": [["ctx"]] * n,
            "response": ["resp"] * n,
            "reference": ["ref"] * n,
            "faithfulness": [0.8] * n,
        }
    )


def _fake_message(**overrides):
    values = {"content": "An answer.", "latency_ms": 100, "input_tokens": 200, "output_tokens": 50}
    return Mock(**{**values, **overrides})


def _run(workspace, golden_path, ask, *args, scores=1, strategy_patch="ask_with_contexts"):
    fake_evaluation = Mock()
    fake_evaluation.to_pandas.return_value = _fake_scores(scores)
    out = StringIO()
    with (
        patch(f"{_COMMAND}.GOLDEN_SET_PATH", golden_path),
        patch(f"{_COMMAND}.{strategy_patch}", ask),
        patch(f"{_COMMAND}.run_evaluation", return_value=fake_evaluation) as run_evaluation,
        patch(f"{_COMMAND}.get_retriever") as get_retriever,
    ):
        call_command("evaluate", "--workspace", str(workspace.id), *args, stdout=out)
    return out.getvalue(), run_evaluation, get_retriever


def test_evaluate_reports_retrieval_hit_rate_and_writes_a_report(tmp_path, settings) -> None:
    settings.LLM_MODEL = "claude-test-model"
    workspace = WorkspaceFactory()
    UserFactory()
    hit_document = DocumentFactory(source__workspace=workspace, path="docs/a.md")
    other_document = DocumentFactory(source__workspace=workspace, path="docs/other.md")
    hit_chunk = ChunkFactory(document=hit_document, content="the answer")
    golden_path = _write_golden_set(
        tmp_path,
        [
            _entry("What does the backend use?", ["docs/a.md"], kind="factual"),
            _entry("A question retrieval will miss.", ["docs/other.md"]),
        ],
    )
    ask = Mock(return_value=(_fake_message(), [RetrievalResult(chunk=hit_chunk, score=0.9)]))
    output_path = tmp_path / "report.json"

    output, _, _ = _run(workspace, golden_path, ask, "--output", str(output_path), scores=2)

    # Both questions get the same stubbed retrieval result (the hit_chunk),
    # so only the first, whose expected document it belongs to, is a hit.
    assert "Retrieval hit rate: 1/2" in output
    assert "faithfulness: 0.800" in output

    report = json.loads(output_path.read_text())
    assert report["strategy"] == "direct"
    assert report["retrieval_hit_rate"] == 0.5
    assert report["aggregate"] == {
        "faithfulness": 0.8,
        "avg_latency_ms": 100.0,
        "avg_input_tokens": 200.0,
        "avg_output_tokens": 50.0,
    }
    assert [q["retrieval_hit"] for q in report["questions"]] == [True, False]
    assert [q["kind"] for q in report["questions"]] == ["factual", None]

    # What a reader needs to interpret the numbers and repeat the run.
    assert report["answer_model"] == "claude-test-model"
    assert report["judge_model"] == "claude-test-model"
    assert report["retrieval_strategy"] == settings.RETRIEVAL_STRATEGY
    assert report["embedding"] == "fake"
    assert report["reranker"] == "fake"
    assert report["corpus"] == [
        {"path": "docs/a.md", "sha256": hit_document.content_hash},
        {"path": "docs/other.md", "sha256": other_document.content_hash},
    ]

    # Every golden-set question gets its own scratch conversation, deleted
    # right after -- eval runs must not pollute real conversation history.
    assert Conversation.objects.count() == 0


def test_evaluate_creates_the_report_folder_before_the_first_question(tmp_path) -> None:
    workspace = WorkspaceFactory()
    UserFactory()
    document = DocumentFactory(source__workspace=workspace, path="docs/a.md")
    chunk = ChunkFactory(document=document)
    golden_path = _write_golden_set(tmp_path, [_entry()])
    output_path = tmp_path / "reports" / "direct.json"
    folder_ready_when_asked = []

    def ask(conversation, question):
        folder_ready_when_asked.append(output_path.parent.is_dir())
        return _fake_message(), [RetrievalResult(chunk=chunk, score=0.9)]

    _run(workspace, golden_path, ask, "--output", str(output_path))

    # The report is written after every paid call: a missing folder must not lose it.
    assert folder_ready_when_asked == [True]
    assert json.loads(output_path.read_text())["golden_set_size"] == 1


def test_evaluate_refuses_a_folder_as_the_report_path_before_any_question(tmp_path) -> None:
    workspace = WorkspaceFactory()
    UserFactory()
    DocumentFactory(source__workspace=workspace, path="docs/a.md")
    golden_path = _write_golden_set(tmp_path, [_entry()])
    ask = Mock()

    with pytest.raises(CommandError, match="not a folder"):
        _run(workspace, golden_path, ask, "--output", str(tmp_path))

    ask.assert_not_called()


def test_a_question_that_needs_two_documents_is_a_hit_only_when_both_are_retrieved(
    tmp_path,
) -> None:
    workspace = WorkspaceFactory()
    UserFactory()
    first = DocumentFactory(source__workspace=workspace, path="docs/a.md")
    DocumentFactory(source__workspace=workspace, path="docs/b.md")
    chunk = ChunkFactory(document=first)
    golden_path = _write_golden_set(tmp_path, [_entry(documents=["docs/a.md", "docs/b.md"])])
    ask = Mock(return_value=(_fake_message(), [RetrievalResult(chunk=chunk, score=0.9)]))

    output, _, _ = _run(workspace, golden_path, ask)

    assert "Retrieval hit rate: 0/1" in output


def test_the_judge_scores_the_answer_without_its_citation_markers(tmp_path) -> None:
    workspace = WorkspaceFactory()
    UserFactory()
    document = DocumentFactory(source__workspace=workspace, path="docs/a.md")
    chunk = ChunkFactory(document=document)
    golden_path = _write_golden_set(tmp_path, [_entry()])
    message = _fake_message(content="Postgres stores the vectors.[1] Backups cover them.[1][2]")
    ask = Mock(return_value=(message, [RetrievalResult(chunk=chunk, score=0.9)]))

    _, run_evaluation, _ = _run(workspace, golden_path, ask)

    ((sample,),) = run_evaluation.call_args.args
    assert sample.response == "Postgres stores the vectors. Backups cover them."


def test_evaluate_stops_when_an_expected_document_is_not_indexed(tmp_path) -> None:
    workspace = WorkspaceFactory()
    UserFactory()
    DocumentFactory(source__workspace=workspace, path="docs/a.md")
    golden_path = _write_golden_set(tmp_path, [_entry(documents=["docs/a.md", "docs/gone.md"])])
    ask = Mock()

    with pytest.raises(CommandError, match=r"docs/gone\.md.*load_eval_corpus"):
        _run(workspace, golden_path, ask)

    ask.assert_not_called()


def test_evaluate_ignores_a_document_deleted_from_the_corpus(tmp_path) -> None:
    workspace = WorkspaceFactory()
    UserFactory()
    DocumentFactory(source__workspace=workspace, path="docs/a.md", deleted=True)
    golden_path = _write_golden_set(tmp_path, [_entry()])

    with pytest.raises(CommandError, match="not indexed"):
        _run(workspace, golden_path, Mock())


def test_evaluate_warms_the_retriever_up_before_the_first_timed_question(tmp_path) -> None:
    workspace = WorkspaceFactory()
    UserFactory()
    document = DocumentFactory(source__workspace=workspace, path="docs/a.md")
    chunk = ChunkFactory(document=document)
    golden_path = _write_golden_set(tmp_path, [_entry()])
    events: list[str] = []

    def ask(conversation, question):
        events.append("ask")
        return _fake_message(), [RetrievalResult(chunk=chunk, score=0.9)]

    with patch(f"{_COMMAND}.get_retriever") as get_retriever:
        get_retriever.return_value.search.side_effect = lambda *a, **k: events.append("warm-up")
        fake_evaluation = Mock()
        fake_evaluation.to_pandas.return_value = _fake_scores(1)
        with (
            patch(f"{_COMMAND}.GOLDEN_SET_PATH", golden_path),
            patch(f"{_COMMAND}.ask_with_contexts", ask),
            patch(f"{_COMMAND}.run_evaluation", return_value=fake_evaluation),
        ):
            call_command("evaluate", "--workspace", str(workspace.id), stdout=StringIO())

    assert events == ["warm-up", "ask"]


def test_evaluate_respects_limit(tmp_path) -> None:
    workspace = WorkspaceFactory()
    UserFactory()
    document = DocumentFactory(source__workspace=workspace, path="docs/a.md")
    chunk = ChunkFactory(document=document)
    golden_path = _write_golden_set(tmp_path, [_entry(f"question {i}") for i in range(5)])
    ask = Mock(return_value=(_fake_message(), [RetrievalResult(chunk=chunk, score=0.9)]))

    _, run_evaluation, _ = _run(workspace, golden_path, ask, "--limit", "2", scores=2)

    assert ask.call_count == 2
    (call,) = run_evaluation.call_args_list
    assert len(call.args[0]) == 2


def test_evaluate_strategy_agentic_calls_ask_agentic_not_ask_with_contexts(tmp_path) -> None:
    workspace = WorkspaceFactory()
    UserFactory()
    document = DocumentFactory(source__workspace=workspace, path="docs/a.md")
    chunk = ChunkFactory(document=document)
    golden_path = _write_golden_set(tmp_path, [_entry()])
    ask_agentic = Mock(
        return_value=(
            _fake_message(latency_ms=9000, input_tokens=500, output_tokens=80),
            [RetrievalResult(chunk=chunk, score=0.9)],
        )
    )

    with patch(f"{_COMMAND}.ask_with_contexts") as ask_direct:
        output, _, _ = _run(
            workspace,
            golden_path,
            ask_agentic,
            "--strategy",
            "agentic",
            strategy_patch="ask_agentic",
        )

    assert ask_agentic.call_count == 1
    ask_direct.assert_not_called()
    assert "=== Aggregate scores (agentic) ===" in output
