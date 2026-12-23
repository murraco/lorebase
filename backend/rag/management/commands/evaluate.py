import json
from pathlib import Path
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from core.models import User
from rag.chat.agentic import ask_agentic
from rag.chat.citations import strip_markers
from rag.chat.service import ask_with_contexts
from rag.evaluation.corpus import resolve_workspace
from rag.evaluation.ragas_eval import build_sample, judge_model, run_evaluation
from rag.models import Conversation
from rag.retrieval.factory import get_retriever
from sources.models import Document

GOLDEN_SET_PATH = Path(__file__).resolve().parents[2] / "evaluation" / "golden_set.json"

_STRATEGIES = ("agentic", "direct")

# Everything to_pandas() adds beyond the golden-set input fields is a
# RAGAS metric column -- named this way so a future fifth metric shows up
# in the report automatically, without this file needing to know its name.
_NON_METRIC_COLUMNS = {"user_input", "retrieved_contexts", "response", "reference"}


class Command(BaseCommand):
    help = (
        "Run the golden set through the live RAG pipeline and score it with RAGAS. "
        "Load the corpus it is written for first: manage.py load_eval_corpus."
    )

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument(
            "--workspace",
            type=str,
            default=None,
            help="Workspace id to evaluate against. Required unless exactly one workspace exists.",
        )
        parser.add_argument(
            "--limit",
            type=int,
            default=None,
            help="Only run the first N golden-set questions (cheap smoke check, not a full score).",
        )
        parser.add_argument(
            "--output",
            type=str,
            default=None,
            help="Also write a JSON report here, to diff against a later run.",
        )
        parser.add_argument(
            "--strategy",
            choices=sorted(_STRATEGIES),
            default="direct",
            help="Which pipeline to evaluate: fixed retrieval before answering (direct, "
            "default) or an LLM-controlled search tool loop (agentic).",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        workspace = resolve_workspace(options["workspace"])
        user = User.objects.first()
        if user is None:
            raise CommandError("No user exists yet.")
        # Built here, not at module level: a dict keyed to these names at
        # import time would capture direct references to the real
        # functions, immune to tests patching
        # rag.management.commands.evaluate.ask_with_contexts/ask_agentic
        # afterward. Referencing the bare names inside handle() instead
        # means each call re-reads this module's current globals.
        ask = {"direct": ask_with_contexts, "agentic": ask_agentic}[options["strategy"]]

        golden_set = json.loads(GOLDEN_SET_PATH.read_text())
        if options["limit"]:
            golden_set = golden_set[: options["limit"]]

        corpus = {
            path: content_hash
            for path, content_hash in Document.objects.filter(
                source__workspace=workspace, deleted=False
            )
            .order_by("path")
            .values_list("path", "content_hash")
        }
        missing = sorted(
            {path for item in golden_set for path in item["expected_document"]} - corpus.keys()
        )
        if missing:
            # Without this a missing corpus would read as a retrieval hit rate of 0.
            raise CommandError(
                "These expected documents are not indexed in the workspace: "
                f"{', '.join(missing)}. Load them with manage.py load_eval_corpus."
            )

        output = Path(options["output"]) if options["output"] else None
        if output is not None:
            # The report is written only after every paid answer and judge call,
            # so its folder is made now and a path that cannot take it fails here.
            if output.is_dir():
                raise CommandError(f"--output must be a file path, not a folder: {output}")
            output.parent.mkdir(parents=True, exist_ok=True)

        # The first search loads the embedding model and the reranker, seconds
        # that belong to starting the process, not to answering a question.
        get_retriever().search("warm up", workspace_id=workspace.id, top_k=1)

        rows: list[dict[str, Any]] = []
        samples = []
        for i, item in enumerate(golden_set, start=1):
            self.stdout.write(f"[{i}/{len(golden_set)}] {item['question']}")
            # A fresh Conversation per question, deleted right after: golden-set
            # questions are independent single-turn samples, not a thread, and
            # persisting them for real would mix synthetic eval traffic into
            # the dashboard's real cost/latency/query-volume metrics.
            conversation = Conversation.objects.create(workspace=workspace, user=user)
            try:
                message, results = ask(conversation, item["question"])
                # Document-level only, not by section: a topic is often covered
                # from more than one heading of the same document, and the
                # chunker merges short sections into their neighbours. A question
                # that needs two documents only counts as a hit when both were
                # retrieved.
                retrieved_paths = {result.chunk.document.path for result in results}
                hit = set(item["expected_document"]) <= retrieved_paths
                samples.append(
                    build_sample(
                        question=item["question"],
                        retrieved_contexts=[result.chunk.content for result in results],
                        # The judge reads prose: "[1]" markers are for the app's
                        # citation chips, not part of the claim being scored.
                        response=strip_markers(message.content),
                        reference=item["reference_answer"],
                    )
                )
                rows.append(
                    {
                        "question": item["question"],
                        "kind": item.get("kind"),
                        "expected_document": item["expected_document"],
                        "retrieval_hit": hit,
                        # Not RAGAS's business, but exactly the cost signal
                        # agentic's variability makes worth tracking: quality
                        # gains only mean something next to what they cost.
                        # Both are for the whole request: every model call,
                        # retrieval and reranking included, the same for both
                        # strategies.
                        "latency_ms": message.latency_ms,
                        "input_tokens": message.input_tokens,
                        "output_tokens": message.output_tokens,
                    }
                )
            finally:
                conversation.delete()

        hit_count = sum(row["retrieval_hit"] for row in rows)
        self.stdout.write("")
        self.stdout.write(f"Retrieval hit rate: {hit_count}/{len(rows)}")
        self.stdout.write("Scoring with RAGAS (one real judge-LLM call per metric per question)...")

        evaluation = run_evaluation(samples)
        scores = evaluation.to_pandas()
        metric_columns = [c for c in scores.columns if c not in _NON_METRIC_COLUMNS]
        # RAGAS preserves input order in its output, so positional alignment
        # with `rows` (built from the same `samples` list, same order) holds.
        for row, (_, score_row) in zip(rows, scores.iterrows(), strict=True):
            row.update({column: float(score_row[column]) for column in metric_columns})

        avg_latency_ms = sum(row["latency_ms"] for row in rows) / len(rows)
        avg_input_tokens = sum(row["input_tokens"] for row in rows) / len(rows)
        avg_output_tokens = sum(row["output_tokens"] for row in rows) / len(rows)

        self.stdout.write("")
        self.stdout.write(self.style.SUCCESS(f"=== Aggregate scores ({options['strategy']}) ==="))
        for column in metric_columns:
            self.stdout.write(f"  {column}: {scores[column].mean():.3f}")
        self.stdout.write(f"  avg_latency_ms: {avg_latency_ms:.0f}")
        self.stdout.write(f"  avg_input_tokens: {avg_input_tokens:.0f}")
        self.stdout.write(f"  avg_output_tokens: {avg_output_tokens:.0f}")

        if output is not None:
            report = {
                "workspace": str(workspace.id),
                "strategy": options["strategy"],
                # What is needed to read the numbers and to repeat the run.
                "answer_model": settings.LLM_MODEL,
                "judge_model": judge_model(),
                "retrieval_strategy": settings.RETRIEVAL_STRATEGY,
                "embedding": _provider_and_model(
                    settings.EMBEDDING_PROVIDER,
                    settings.LOCAL_EMBEDDING_MODEL,
                    settings.EMBEDDING_MODEL,
                ),
                "reranker": _provider_and_model(
                    settings.RERANK_PROVIDER, settings.LOCAL_RERANK_MODEL, settings.RERANK_MODEL
                ),
                "corpus": [{"path": path, "sha256": digest} for path, digest in corpus.items()],
                "golden_set_size": len(golden_set),
                "retrieval_hit_rate": hit_count / len(rows),
                "aggregate": {
                    **{column: float(scores[column].mean()) for column in metric_columns},
                    "avg_latency_ms": avg_latency_ms,
                    "avg_input_tokens": avg_input_tokens,
                    "avg_output_tokens": avg_output_tokens,
                },
                "questions": rows,
            }
            output.write_text(json.dumps(report, indent=2))
            self.stdout.write(f"Report written to {output}")


def _provider_and_model(provider: str, local_model: str, hosted_model: str) -> str:
    if provider == "local":
        return f"local: {local_model}"
    if provider == "fake":
        return "fake"
    return f"{provider}: {hosted_model}"
