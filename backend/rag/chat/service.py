import time
from collections.abc import Sequence
from decimal import Decimal
from typing import Any

from django.conf import settings
from django.db import transaction
from opentelemetry import trace
from opentelemetry.semconv._incubating.attributes import gen_ai_attributes as gen_ai

from rag.chat.citations import find_markers, render_markers, supporting_spans
from rag.chat.prompting import ANSWER_TOOL, SYSTEM_PROMPT, Note, build_context
from rag.chat.rewriting import rewrite_query
from rag.llm.factory import get_llm_provider
from rag.models import Citation, Conversation, Message
from rag.retrieval.base import RetrievalResult
from rag.retrieval.factory import get_retriever

_tracer = trace.get_tracer("lorebase.chat")


def ask(conversation: Conversation, question: str) -> Message:
    """The end-to-end RAG turn -- see _ask() for what it actually does.
    Public callers only ever need the persisted Message; ask_with_contexts()
    exists alongside this for the one caller (the evaluation harness) that
    also needs to know what was retrieved.
    """
    message, _results = _ask(conversation, question)
    return message


def ask_with_contexts(
    conversation: Conversation, question: str
) -> tuple[Message, list[RetrievalResult]]:
    """Like ask(), but also returns the retrieval results actually fed to
    the LLM as context -- RAGAS calls the chunk text retrieved_contexts,
    and it's also how the evaluation harness checks a golden-set
    question's expected_document/expected_heading were really among them.
    Returning RetrievalResult (chunk + score) rather than plain strings
    keeps both uses possible from one call: the harness needs
    result.chunk.content for RAGAS and result.chunk.document.title /
    result.chunk.heading_path for the hit check.
    """
    return _ask(conversation, question)


def _ask(conversation: Conversation, question: str) -> tuple[Message, list[RetrievalResult]]:
    """rewrite the question into a search query (always one LLM call) ->
    retrieve -> build a prompt out of the *actually retrieved* chunks ->
    force a structured answer -> keep only citations that were genuinely
    part of that context -> persist. Nothing before "force a structured
    answer" touches the LLM except the rewrite step.

    The stored latency, tokens and cost cover the whole turn: the rewrite
    call, retrieval and reranking, and the answer call. The agentic path
    measures the same way, so the two can be compared.

    Worth being explicit about what this does NOT do: the answer call
    below is given only the retrieved context and the current question —
    never the conversation's previous turns. The LLM answering has no
    memory of what it just said; all conversational continuity lives in
    rewrite_query(), which does read the full history to resolve
    references before retrieval. That keeps cost and latency flat per
    turn regardless of conversation length, and keeps citation validation
    trivially sound (the notes only ever hold this turn's context, so a
    number carried over from an earlier turn can't point at an old chunk).
    The cost is that the assistant can't refer back to its own earlier
    answers.
    """
    with _tracer.start_as_current_span("rag.ask") as turn_span:
        start = time.monotonic()
        turn_span.set_attribute("lorebase.conversation_id", str(conversation.id))

        _set_title_if_first_message(conversation, question)
        Message.objects.create(conversation=conversation, role=Message.Role.USER, content=question)

        with _tracer.start_as_current_span("rag.rewrite_query"):
            rewritten = rewrite_query(conversation, question)

        # No span of its own here: get_retriever() returns a chain of
        # Retriever wrappers each already decorated with @traced_search
        # (rag/retrieval/tracing.py), so this one call already produces a
        # full nested span tree for whatever strategy is configured.
        results = get_retriever().search(
            rewritten.text, workspace_id=conversation.workspace_id, top_k=5
        )

        notes = [
            Note(number=rank, chunk=result.chunk, score=result.score)
            for rank, result in enumerate(results, start=1)
        ]
        context = build_context(notes)
        user_content = f"{context}\n\nQuestion: {question}" if results else f"Question: {question}"

        with _tracer.start_as_current_span("rag.llm_call") as llm_span:
            llm_span.set_attribute(gen_ai.GEN_AI_PROVIDER_NAME, settings.LLM_PROVIDER)
            llm_span.set_attribute(gen_ai.GEN_AI_REQUEST_MODEL, settings.LLM_MODEL)
            result = get_llm_provider().stream_tool(
                system=SYSTEM_PROMPT,
                messages=[{"role": "user", "content": user_content}],
                tool=ANSWER_TOOL,
            )
            llm_span.set_attribute(gen_ai.GEN_AI_USAGE_INPUT_TOKENS, result.input_tokens)
            llm_span.set_attribute(gen_ai.GEN_AI_USAGE_OUTPUT_TOKENS, result.output_tokens)
            call_cost = _estimate_cost(result.input_tokens, result.output_tokens)
            # Not a gen_ai.* attribute: cost-per-token isn't part of the
            # stable semantic conventions yet (checked — only usage/token
            # counts are), so this stays a plain namespaced attribute
            # rather than guessing at a standard that doesn't exist.
            if call_cost is not None:
                llm_span.set_attribute("lorebase.cost_usd", float(call_cost))

        input_tokens = rewritten.input_tokens + result.input_tokens
        output_tokens = rewritten.output_tokens + result.output_tokens
        latency_ms = int((time.monotonic() - start) * 1000)

        message = save_answer(
            conversation,
            result.output,
            notes,
            latency_ms=latency_ms,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost=_estimate_cost(input_tokens, output_tokens),
        )
        turn_span.set_attribute("lorebase.retrieved_count", len(results))
        return message, results


def save_answer(
    conversation: Conversation,
    output: dict[str, Any],
    notes: Sequence[Note],
    *,
    latency_ms: int,
    input_tokens: int,
    output_tokens: int,
    cost: Decimal | None,
) -> Message:
    """Persists the assistant's answer with the citations the server could
    verify, shared by the direct and agentic paths.

    The one place where "every citation points at a real source" is
    enforced: a marker survives only if its number is a note of this turn.
    Anything else (a typo, a number from an earlier turn, a plausible guess)
    is removed from the text and never becomes a Citation. Survivors are
    renumbered by retrieval rank, so the number a reader sees means "how the
    retriever ranked this", not the order the model happened to use, and
    each citation keeps the passage sentences that back its claims.
    """
    notes_by_number = {note.number: note for note in notes}
    answer = str(output.get("answer", ""))
    markers = find_markers(answer, notes_by_number.keys())
    cited = sorted({number for marker in markers for number in marker.notes})
    display = {number: position for position, number in enumerate(cited, start=1)}
    claims: dict[int, list[str]] = {number: [] for number in cited}
    for marker in markers:
        for number in marker.notes:
            claims[number].append(marker.claim)

    with transaction.atomic():
        message = Message.objects.create(
            conversation=conversation,
            role=Message.Role.ASSISTANT,
            content=render_markers(answer, markers, display),
            latency_ms=latency_ms,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost=cost,
            retrieved_count=len(notes),
        )
        Citation.objects.bulk_create(
            Citation(
                message=message,
                chunk=notes_by_number[number].chunk,
                rank=number,
                score=notes_by_number[number].score,
                highlights=[
                    [start, end]
                    for start, end in supporting_spans(
                        notes_by_number[number].chunk.content, claims[number]
                    )
                ],
            )
            for number in cited
        )
    # The caller's turn span (rag.ask or rag.ask_agentic) is the current one.
    trace.get_current_span().set_attribute("lorebase.citations_count", len(cited))
    return message


TITLE_MAX_LENGTH = 60


def _set_title_if_first_message(conversation: Conversation, question: str) -> None:
    """Names a conversation after the question that started it, so a
    history list has something to show. Derived from the question rather
    than generated by an LLM: an extra call per conversation isn't worth
    it for a label, and the first question is usually a good summary of
    what the conversation is about anyway.

    Runs before the user Message is created, so "no messages yet" is a
    reliable test for "this is the first turn".
    """
    if conversation.title or conversation.messages.exists():
        return
    title = " ".join(question.split())
    if len(title) > TITLE_MAX_LENGTH:
        title = title[: TITLE_MAX_LENGTH - 1].rstrip() + "…"
    conversation.title = title
    conversation.save(update_fields=["title"])


def _estimate_cost(input_tokens: int, output_tokens: int) -> Decimal | None:
    input_rate = settings.LLM_COST_PER_MILLION_INPUT_TOKENS_USD
    output_rate = settings.LLM_COST_PER_MILLION_OUTPUT_TOKENS_USD
    if not input_rate and not output_rate:
        return None
    cost = input_tokens * Decimal(str(input_rate)) + output_tokens * Decimal(str(output_rate))
    return cost / Decimal("1_000_000")
