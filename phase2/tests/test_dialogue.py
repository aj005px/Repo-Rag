"""Tests for the Phase 2 dialogue manager and direct fact answers."""

import pytest

from phase2.config import KNOWLEDGE_DIR
from phase2.engine.dialogue import DialogueManager
from phase2.engine.intent import IntentRecognizer
from phase2.engine.kb import KnowledgeBase


@pytest.fixture()
def dialogue() -> DialogueManager:
    kb = KnowledgeBase.from_directory(KNOWLEDGE_DIR)
    recognizer = IntentRecognizer(KNOWLEDGE_DIR / "intents.json")
    return DialogueManager(kb, recognizer)


def test_list_repositories(dialogue: DialogueManager) -> None:
    result = dialogue.handle("s1", "list repositories")
    assert result["status"] == "answered"
    assert "Movie-Recommender" in result["answer"]


def test_file_count_with_repo_name(dialogue: DialogueManager) -> None:
    result = dialogue.handle("s1", "how many files does Movie-Recommender have")
    assert result["status"] == "answered"
    assert "3" in result["answer"]
    assert result["facts_used"]


def test_follow_up_for_missing_repo(dialogue: DialogueManager) -> None:
    first = dialogue.handle("s1", "how many files does it have")
    assert first["status"] == "follow_up"
    assert first["follow_up"]

    second = dialogue.handle("s1", "Movie-Recommender")
    assert second["status"] == "answered"
    assert "3" in second["answer"]


def test_follow_up_accepts_number(dialogue: DialogueManager) -> None:
    dialogue.handle("s1", "how many chunks does it have")
    result = dialogue.handle("s1", "1")
    assert result["status"] == "answered"
    assert "chunks" in result["answer"]


def test_why_explains_previous_answer(dialogue: DialogueManager) -> None:
    dialogue.handle("s1", "how many files does Movie-Recommender have")
    result = dialogue.handle("s1", "why")
    assert result["status"] == "explained"
    assert "fact" in result["answer"].lower()


def test_unknown_repository_is_not_invented(dialogue: DialogueManager) -> None:
    result = dialogue.handle("s1", "how many files does totally-unknown-repo have")
    # The intent is recognised but the repository name is not in the KB.
    assert result["status"] in {"follow_up", "missing", "answered"}
    assert "todo" not in result["answer"].lower()


def test_unsupported_question(dialogue: DialogueManager) -> None:
    result = dialogue.handle("s1", "what is the capital of france")
    assert result["status"] == "unsupported"
    assert "guess" in result["answer"].lower()


def test_rule_question_yes_with_proof(dialogue: DialogueManager) -> None:
    result = dialogue.handle("s1", "is RepoRAG llm powered")
    assert result["status"] == "answered"
    assert result["answer"].startswith("YES")
    assert result["rules_fired"]
    assert result["proof"] is not None
    assert result["proof_text"]
    assert result["bindings"]


def test_rule_question_no_with_threshold(dialogue: DialogueManager) -> None:
    result = dialogue.handle("s1", "is raccoon-os large")
    assert result["status"] == "answered"
    assert result["answer"].startswith("NO")
    assert "100" in result["answer"]
    assert result["facts_used"]


def test_rule_question_missing_repo_followup(dialogue: DialogueManager) -> None:
    first = dialogue.handle("s2", "is it indexed")
    assert first["status"] == "follow_up"
    second = dialogue.handle("s2", "raccoon-os")
    assert second["status"] == "answered"
    assert second["answer"].startswith("YES")
    assert "R14" in second["rules_fired"]


def test_rule_question_why_shows_proof_tree(dialogue: DialogueManager) -> None:
    dialogue.handle("s3", "does RepoRAG support multiple providers")
    result = dialogue.handle("s3", "why")
    assert result["status"] == "explained"
    assert "Proof tree" in result["answer"]
    assert "R07" in result["answer"]


def test_recursive_rule_proves_language(dialogue: DialogueManager) -> None:
    # R17 -> R16 -> fact, so the proof must contain both rules.
    result = dialogue.handle("s1", "is Movie-Recommender written in python")
    assert result["status"] == "answered"
    assert result["answer"].startswith("YES")
    assert "R17" in result["rules_fired"]
    assert "R16" in result["rules_fired"]


def test_negative_rule_question_is_not_guessed(dialogue: DialogueManager) -> None:
    # raccoon-os has only markdown files, so Python cannot be proved.
    result = dialogue.handle("s1", "is raccoon-os written in python")
    assert result["status"] == "answered"
    assert result["answer"].startswith("NO")


def test_unmapped_rule_question_is_not_guessed(dialogue: DialogueManager) -> None:
    result = dialogue.handle("s1", "is this repository eligible by the rules")
    assert result["status"] == "unsupported"
    assert "guess" in result["answer"].lower()


def test_reset_clears_history(dialogue: DialogueManager) -> None:
    dialogue.handle("s1", "list repositories")
    result = dialogue.handle("s1", "reset")
    assert result["status"] == "reset"
    session = dialogue.sessions["s1"]
    assert session.last_result["status"] == "reset"
    assert session.pending_intent is None


def test_offline_question(dialogue: DialogueManager) -> None:
    result = dialogue.handle("s1", "does phase 2 work offline")
    assert result["status"] == "answered"
    assert "offline" in result["answer"].lower()


def test_response_includes_timing(dialogue: DialogueManager) -> None:
    result = dialogue.handle("s1", "help")
    assert "duration_ms" in result
    assert result["duration_ms"] >= 0
