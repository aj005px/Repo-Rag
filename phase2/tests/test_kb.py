"""Tests for the Phase 2 knowledge-base loader."""

import pytest

from phase2.config import KNOWLEDGE_DIR
from phase2.engine.kb import KnowledgeBase, KnowledgeBaseError
from phase2.engine.terms import Atom, Fact, Rule


@pytest.fixture(scope="module")
def kb() -> KnowledgeBase:
    return KnowledgeBase.from_directory(KNOWLEDGE_DIR)


def test_loads_facts(kb: KnowledgeBase) -> None:
    assert len(kb.facts) >= 40


def test_every_fact_has_provenance(kb: KnowledgeBase) -> None:
    for fact in kb.facts:
        assert fact.id
        assert fact.source, f"{fact.id} has no source"
        assert fact.text, f"{fact.id} has no text"


def test_repositories(kb: KnowledgeBase) -> None:
    repos = kb.repositories()
    assert "aj005px/Movie-Recommender" in repos
    assert "aj005px/raccoon-os" in repos


def test_prefix_lookup(kb: KnowledgeBase) -> None:
    fact = kb.first_fact("repo_file_count", "aj005px/Movie-Recommender")
    assert fact is not None
    assert fact.atom.args[1] == 3


def test_wildcard_lookup(kb: KnowledgeBase) -> None:
    facts = kb.find_facts("repo_language_count", "aj005px/Movie-Recommender", None, None)
    assert facts
    languages = {fact.atom.args[1] for fact in facts}
    assert "python" in languages


def test_summary_shape(kb: KnowledgeBase) -> None:
    summary = kb.summary()
    assert summary["facts"] == len(kb.facts)
    assert "indexed_repository" in summary["predicates"]


def test_duplicate_fact_ids_rejected() -> None:
    fact = Fact("F001", Atom("predicate", ("x",)), "src", "text")
    with pytest.raises(KnowledgeBaseError):
        KnowledgeBase([fact, fact], [])


def test_unsafe_head_variable_rejected() -> None:
    rule = Rule(
        id="R1",
        head=Atom("result", ("?x", "?y")),
        body=(Atom("condition", ("?x",)),),
        explanation="bad",
    )
    with pytest.raises(KnowledgeBaseError):
        KnowledgeBase([], [rule])
