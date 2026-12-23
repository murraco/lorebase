from collections.abc import Sequence
from dataclasses import dataclass

from ingestion.models import Chunk
from rag.llm.base import ToolSpec

SYSTEM_PROMPT = (
    "You answer questions using ONLY the numbered notes provided below. "
    "Every claim in your answer must be grounded in these notes. Call the "
    "provide_answer tool with your answer. Cite as you write: right after "
    "each sentence that uses a note, put that note's number in square "
    "brackets, like this: The index lives in Postgres.[2] A sentence that "
    "draws on two notes gets both numbers: [2][4]. Only use numbers of notes "
    "you were given. If the notes don't contain the answer, say so honestly "
    "instead of guessing."
)

ANSWER_TOOL = ToolSpec(
    name="provide_answer",
    description="Provide the answer to the user's question, citing the notes it uses.",
    input_schema={
        "type": "object",
        "properties": {
            "answer": {
                "type": "string",
                "description": (
                    "The answer, in Markdown, with [n] right after each sentence that uses note n."
                ),
            },
        },
        "required": ["answer"],
    },
)


@dataclass(frozen=True)
class Note:
    """A chunk as the model saw it. `number` is the order it entered the
    context, which is also its retrieval rank: a citation marker `[n]` from
    the model can only ever resolve to one of these."""

    number: int
    chunk: Chunk
    score: float


def build_context(notes: Sequence[Note]) -> str:
    return "\n\n".join(
        f"[{note.number}] (from {note.chunk.document.path})\n{note.chunk.content_with_heading}"
        for note in notes
    )
