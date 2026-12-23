import time
from unittest.mock import patch

import pytest

from ingestion.factories import ChunkFactory
from rag.chat.rewriting import RewrittenQuery
from rag.chat.service import ask, ask_with_contexts
from rag.factories import ConversationFactory
from rag.llm.base import ChatResult, ToolCallResult
from rag.llm.factory import get_llm_provider
from rag.models import Citation, Message
from rag.retrieval.base import RetrievalResult
from sources.factories import DocumentFactory

pytestmark = pytest.mark.django_db


class _StubRetriever:
    def __init__(self, results: list[RetrievalResult]) -> None:
        self._results = results

    def search(self, query, *, workspace_id, top_k=10, filters=None):
        return self._results


@pytest.fixture(autouse=True)
def _clear_llm_cache():
    get_llm_provider.cache_clear()
    yield
    get_llm_provider.cache_clear()


def _ask_with_stubbed_retrieval(conversation, question, results, tool_output):
    fake_llm = get_llm_provider()
    fake_llm.next_tool_result = ToolCallResult(
        output=tool_output, input_tokens=100, output_tokens=20
    )
    with patch("rag.chat.service.get_retriever", return_value=_StubRetriever(results)):
        return ask(conversation, question)


def test_ask_persists_both_the_user_and_assistant_messages() -> None:
    conversation = ConversationFactory()
    document = DocumentFactory(source__workspace=conversation.workspace)
    chunk = ChunkFactory(document=document, content="Hybrid search combines BM25 and embeddings.")

    message = _ask_with_stubbed_retrieval(
        conversation,
        "How does hybrid search work?",
        [RetrievalResult(chunk=chunk, score=1.0)],
        {"answer": "It combines BM25 with dense retrieval.[1]"},
    )

    assert conversation.messages.count() == 2
    user_message = conversation.messages.get(role=Message.Role.USER)
    assert user_message.content == "How does hybrid search work?"
    assert message.role == Message.Role.ASSISTANT
    assert message.content == "It combines BM25 with dense retrieval.[1]"


def test_ask_with_contexts_returns_the_retrieval_results_alongside_the_message() -> None:
    conversation = ConversationFactory()
    document = DocumentFactory(source__workspace=conversation.workspace)
    chunk = ChunkFactory(document=document, content="Hybrid search combines BM25 and embeddings.")
    results = [RetrievalResult(chunk=chunk, score=0.9)]

    fake_llm = get_llm_provider()
    fake_llm.next_tool_result = ToolCallResult(
        output={"answer": "It combines BM25 with dense retrieval."},
        input_tokens=100,
        output_tokens=20,
    )
    with patch("rag.chat.service.get_retriever", return_value=_StubRetriever(results)):
        message, retrieved = ask_with_contexts(conversation, "How does hybrid search work?")

    assert message.content == "It combines BM25 with dense retrieval."
    # Not just the cited chunks (there are none here) -- every chunk
    # retrieval actually handed to the LLM as context.
    assert retrieved == results


def test_valid_citation_is_persisted() -> None:
    conversation = ConversationFactory()
    document = DocumentFactory(source__workspace=conversation.workspace)
    chunk = ChunkFactory(document=document, content="Real content that gets cited.")

    message = _ask_with_stubbed_retrieval(
        conversation,
        "question",
        [RetrievalResult(chunk=chunk, score=1.0)],
        {"answer": "An answer.[1]"},
    )

    assert Citation.objects.filter(message=message, chunk=chunk).exists()


def test_hallucinated_citation_is_never_persisted() -> None:
    """The core guarantee of citation validation: a note number the model
    cites but that wasn't part of the context it was actually given never
    becomes a Citation row, and its marker leaves the answer text too.
    """
    conversation = ConversationFactory()
    document = DocumentFactory(source__workspace=conversation.workspace)
    real_chunk = ChunkFactory(document=document, content="The only chunk actually retrieved.")

    message = _ask_with_stubbed_retrieval(
        conversation,
        "question",
        [RetrievalResult(chunk=real_chunk, score=1.0)],
        {"answer": "A real claim.[1] A claim about a note never provided.[2]"},
    )

    citations = list(message.citations.all())
    assert len(citations) == 1
    assert citations[0].chunk_id == real_chunk.id
    assert message.content == "A real claim.[1] A claim about a note never provided."


def test_records_latency_tokens_and_cost_of_the_whole_turn(settings) -> None:
    settings.LLM_COST_PER_MILLION_INPUT_TOKENS_USD = 1.0
    settings.LLM_COST_PER_MILLION_OUTPUT_TOKENS_USD = 5.0
    conversation = ConversationFactory()
    document = DocumentFactory(source__workspace=conversation.workspace)
    chunk = ChunkFactory(document=document, content="Some content.")
    get_llm_provider().next_chat_result = ChatResult(
        text="rewritten", input_tokens=40, output_tokens=10
    )

    message = _ask_with_stubbed_retrieval(
        conversation,
        "question",
        [RetrievalResult(chunk=chunk, score=1.0)],
        {"answer": "answer"},
    )

    assert message.latency_ms is not None
    # The rewrite call (40 in, 10 out) and the answer call (100 in, 20 out).
    assert message.input_tokens == 40 + 100
    assert message.output_tokens == 10 + 20
    # 140 * $1/M + 30 * $5/M = 0.00014 + 0.00015 = 0.00029
    assert float(message.cost) == pytest.approx(0.00029)


class _SlowRetriever(_StubRetriever):
    def search(self, query, *, workspace_id, top_k=10, filters=None):
        time.sleep(0.05)
        return super().search(query, workspace_id=workspace_id, top_k=top_k, filters=filters)


def _slow_rewrite(conversation, question):
    time.sleep(0.05)
    return RewrittenQuery(text=question, input_tokens=0, output_tokens=0)


def test_latency_covers_the_rewrite_and_the_retrieval_not_only_the_answer_call() -> None:
    """The fake answer call returns instantly, so anything above 100 ms
    comes from the other two steps. Latency used to time the answer call
    alone, which made the direct path look faster than it is next to the
    agentic path, whose timer already spanned its whole loop.
    """
    conversation = ConversationFactory()
    document = DocumentFactory(source__workspace=conversation.workspace)
    chunk = ChunkFactory(document=document, content="Some content.")
    get_llm_provider().next_tool_result = ToolCallResult(
        output={"answer": "answer"}, input_tokens=1, output_tokens=1
    )

    with (
        patch("rag.chat.service.rewrite_query", _slow_rewrite),
        patch(
            "rag.chat.service.get_retriever",
            return_value=_SlowRetriever([RetrievalResult(chunk=chunk, score=1.0)]),
        ),
    ):
        message = ask(conversation, "question")

    assert message.latency_ms >= 100


def test_works_with_no_retrieval_results() -> None:
    conversation = ConversationFactory()

    message = _ask_with_stubbed_retrieval(
        conversation,
        "question with nothing relevant indexed",
        [],
        {"answer": "I don't have notes about that.[1]"},
    )

    assert message.content == "I don't have notes about that."
    assert not message.citations.exists()


def test_titles_the_conversation_after_its_first_question() -> None:
    conversation = ConversationFactory(title="")

    _ask_with_stubbed_retrieval(conversation, "What did I do in July?", [], {"answer": "a"})

    conversation.refresh_from_db()
    assert conversation.title == "What did I do in July?"


def test_does_not_retitle_the_conversation_on_later_questions() -> None:
    conversation = ConversationFactory(title="")

    _ask_with_stubbed_retrieval(conversation, "First question", [], {"answer": "a"})
    _ask_with_stubbed_retrieval(conversation, "Second question", [], {"answer": "b"})

    conversation.refresh_from_db()
    assert conversation.title == "First question"


def test_truncates_a_long_first_question_into_the_title() -> None:
    conversation = ConversationFactory(title="")
    question = "word " * 40

    _ask_with_stubbed_retrieval(conversation, question, [], {"answer": "a"})

    conversation.refresh_from_db()
    assert len(conversation.title) <= 60
    assert conversation.title.endswith("…")


def test_citations_record_their_retrieval_rank_and_score() -> None:
    conversation = ConversationFactory()
    document = DocumentFactory(source__workspace=conversation.workspace)
    top, second = (
        ChunkFactory(document=document, content="first"),
        ChunkFactory(document=document, content="second"),
    )
    results = [
        RetrievalResult(chunk=top, score=0.91),
        RetrievalResult(chunk=second, score=0.42),
    ]

    message = _ask_with_stubbed_retrieval(
        conversation,
        "q",
        results,
        {"answer": "From the second.[2] From the top one.[1]"},
    )

    citations = list(message.citations.all())
    # Ordered by retrieval position, not by the order the model cited
    # them — the model cited the second chunk first here.
    assert [c.chunk_id for c in citations] == [top.id, second.id]
    assert [c.rank for c in citations] == [1, 2]
    assert citations[0].score == pytest.approx(0.91)
    assert citations[1].score == pytest.approx(0.42)


def test_citation_rank_reflects_position_in_the_full_context() -> None:
    """A chunk retrieved third keeps rank 3 even when the two above it
    were never cited — the number means "how the retriever ranked this",
    which is only true if it survives the model's selection.
    """
    conversation = ConversationFactory()
    document = DocumentFactory(source__workspace=conversation.workspace)
    chunks = [ChunkFactory(document=document, content=f"c{i}") for i in range(3)]
    results = [RetrievalResult(chunk=c, score=1.0 - i / 10) for i, c in enumerate(chunks)]

    message = _ask_with_stubbed_retrieval(conversation, "q", results, {"answer": "Only this.[3]"})

    citation = message.citations.get()
    assert citation.rank == 3
    # The reader sees it as the answer's first source, whatever its rank.
    assert message.content == "Only this.[1]"


def test_markers_are_renumbered_in_retrieval_order() -> None:
    conversation = ConversationFactory()
    document = DocumentFactory(source__workspace=conversation.workspace)
    chunks = [ChunkFactory(document=document, content=f"c{i}") for i in range(4)]
    results = [RetrievalResult(chunk=c, score=1.0 - i / 10) for i, c in enumerate(chunks)]

    message = _ask_with_stubbed_retrieval(
        conversation, "q", results, {"answer": "First claim. [4] Second claim [2][4]."}
    )

    assert message.content == "First claim.[2] Second claim[1][2]."
    assert [c.rank for c in message.citations.all()] == [2, 4]


def test_the_prompt_numbers_the_notes_the_markers_refer_to() -> None:
    conversation = ConversationFactory()
    document = DocumentFactory(source__workspace=conversation.workspace, path="notes/a.md")
    chunks = [ChunkFactory(document=document, content=f"Content {i}.") for i in range(2)]
    results = [RetrievalResult(chunk=c, score=1.0) for c in chunks]

    _ask_with_stubbed_retrieval(conversation, "q", results, {"answer": "a"})

    prompt = get_llm_provider().calls[-1].messages[0]["content"]
    assert "[1] (from notes/a.md)\nContent 0." in prompt
    assert "[2] (from notes/a.md)\nContent 1." in prompt


def test_citations_keep_the_sentences_that_back_their_claims() -> None:
    conversation = ConversationFactory()
    document = DocumentFactory(source__workspace=conversation.workspace)
    content = (
        "Retrieval runs in Postgres. Embeddings live next to the text, so one "
        "transaction writes both."
    )
    chunk = ChunkFactory(document=document, content=content)

    message = _ask_with_stubbed_retrieval(
        conversation,
        "q",
        [RetrievalResult(chunk=chunk, score=1.0)],
        {"answer": "One transaction writes the text and its embeddings.[1]"},
    )

    [(start, end)] = message.citations.get().highlights
    assert content[start:end] == (
        "Embeddings live next to the text, so one transaction writes both."
    )
