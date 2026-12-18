"""Integration tests for the inference engine and the real knowledge base.

These tests connect ``unify``, ``forward_chain``, ``backward_chain`` and the 18
domain rules to the verified facts in ``phase2/knowledge/``.
"""

import pytest

from phase2.config import KNOWLEDGE_DIR
from phase2.engine.inference import backward_chain, forward_chain
from phase2.engine.kb import KnowledgeBase
from phase2.engine.terms import Atom


@pytest.fixture(scope="module")
def kb() -> KnowledgeBase:
    return KnowledgeBase.from_directory(KNOWLEDGE_DIR)


def test_at_least_fifteen_rules(kb: KnowledgeBase) -> None:
    assert len(kb.rules) >= 15


def test_every_rule_fires_in_forward_chain(kb: KnowledgeBase) -> None:
    result = forward_chain(kb.facts, kb.rules)
    fired = set(result.rules_fired)
    expected = {rule.id for rule in kb.rules}
    assert expected <= fired
    assert len(result.derived_facts) > 0


def test_multi_provider_proof_uses_two_facts(kb: KnowledgeBase) -> None:
    result = backward_chain(
        Atom("multi_provider_support", ("RepoRAG",)), kb.facts, kb.rules
    )
    assert result.status == "proved"
    assert "R07" in result.rules_fired
    assert set(result.facts_used) >= {"F013", "F014"}
    assert result.proof is not None


def test_recursive_language_proof_uses_r17_and_r16(kb: KnowledgeBase) -> None:
    result = backward_chain(
        Atom("repo_is_python", ("aj005px/Movie-Recommender",)), kb.facts, kb.rules
    )
    assert result.status == "proved"
    assert result.rules_fired[:2] == ["R17", "R16"]
    assert result.bindings.get("?repo") == "aj005px/Movie-Recommender"


def test_negative_language_goal_is_not_proved(kb: KnowledgeBase) -> None:
    result = backward_chain(
        Atom("repo_is_python", ("aj005px/raccoon-os",)), kb.facts, kb.rules
    )
    assert result.status != "proved"


def test_auth_rule_proves_negative_capability(kb: KnowledgeBase) -> None:
    result = backward_chain(Atom("auth_not_supported", ("RepoRAG",)), kb.facts, kb.rules)
    assert result.status == "proved"
    assert "R12" in result.rules_fired
    assert "F022" in result.facts_used


def test_offline_and_indexing_phase_rules(kb: KnowledgeBase) -> None:
    offline = backward_chain(Atom("offline_capable", ("Phase 2",)), kb.facts, kb.rules)
    indexing = backward_chain(
        Atom("indexing_requires_internet", ("Phase 1",)), kb.facts, kb.rules
    )
    assert offline.status == "proved"
    assert indexing.status == "proved"
    assert "R08" in offline.rules_fired
    assert "R09" in indexing.rules_fired


def test_proof_tree_contains_substitutions_and_fact_leaves(kb: KnowledgeBase) -> None:
    result = backward_chain(
        Atom("public_repo_assistant", ("RepoRAG",)), kb.facts, kb.rules
    )
    assert result.status == "proved"
    assert result.proof is not None

    def walk(node):
        yield node
        for child in node.children:
            yield from walk(child)

    nodes = list(walk(result.proof))
    assert any(node.substitution for node in nodes)
    assert any(node.note.startswith("fact:") for node in nodes)
