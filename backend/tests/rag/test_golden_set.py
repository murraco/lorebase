import json
import re
from collections import Counter

import pytest

from rag.evaluation.corpus import corpus_paths, default_repo_root
from rag.management.commands.evaluate import GOLDEN_SET_PATH

KINDS = {"factual", "comparative", "why", "multi_document"}

REPO_ROOT = default_repo_root()

pytestmark = pytest.mark.skipif(
    not (REPO_ROOT / "docs" / "adr").is_dir(),
    reason="needs a checkout: the Docker image holds only backend/",
)


@pytest.fixture(scope="module")
def golden_set() -> list[dict]:
    return json.loads(GOLDEN_SET_PATH.read_text())


def test_has_thirty_well_formed_questions(golden_set) -> None:
    assert len(golden_set) == 30
    assert len({item["id"] for item in golden_set}) == 30
    assert len({item["question"] for item in golden_set}) == 30
    for item in golden_set:
        assert item["kind"] in KINDS
        assert item["question"].endswith("?")
        assert item["reference_answer"].strip()
        assert item["expected_document"]
        assert (item["kind"] == "multi_document") == (len(item["expected_document"]) > 1)


def test_every_expected_document_is_part_of_the_corpus(golden_set) -> None:
    corpus = set(corpus_paths(REPO_ROOT))
    expected = {path for item in golden_set for path in item["expected_document"]}
    assert expected <= corpus


def test_the_adrs_and_the_mcp_guide_get_at_least_two_questions_each(golden_set) -> None:
    counts = Counter(path for item in golden_set for path in item["expected_document"])
    required = [
        path
        for path in corpus_paths(REPO_ROOT)
        if path.startswith("docs/adr/") or path == "docs/mcp-server.md"
    ]
    assert len(required) == 8
    assert {path: counts[path] for path in required if counts[path] < 2} == {}


def test_the_questions_mix_kinds_and_include_two_document_questions(golden_set) -> None:
    kinds = Counter(item["kind"] for item in golden_set)
    assert set(kinds) == KINDS
    assert kinds["multi_document"] >= 3


def test_every_reference_answer_rests_on_a_quote_found_in_its_document(golden_set) -> None:
    """The reference answers were written from these passages. If a document
    is edited and a passage goes away, the question needs another look."""
    for item in golden_set:
        quoted = {evidence["document"] for evidence in item["evidence"]}
        assert quoted == set(item["expected_document"]), item["id"]
        for evidence in item["evidence"]:
            text = (REPO_ROOT / evidence["document"]).read_text()
            assert evidence["quote"] in text, (
                f"{item['id']}: not found in {evidence['document']}: {evidence['quote']!r}"
            )


def test_the_set_holds_nothing_personal(golden_set) -> None:
    assert not re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", GOLDEN_SET_PATH.read_text())
