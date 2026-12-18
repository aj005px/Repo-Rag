"""Tests for the Phase 2 intent recognizer."""

import pytest

from phase2.config import KNOWLEDGE_DIR
from phase2.engine.intent import IntentRecognizer, tokenize


@pytest.fixture(scope="module")
def recognizer() -> IntentRecognizer:
    return IntentRecognizer(KNOWLEDGE_DIR / "intents.json")


def test_tokenize_removes_stopwords() -> None:
    tokens = tokenize("What are the limitations of the project?")
    assert "the" not in tokens
    assert "limitations" in tokens


def test_list_repositories(recognizer: IntentRecognizer) -> None:
    match = recognizer.classify("list repositories")
    assert match.intent == "list_repositories"


def test_file_count(recognizer: IntentRecognizer) -> None:
    match = recognizer.classify("how many files does Movie-Recommender have")
    assert match.intent == "repo_file_count"


def test_paraphrase(recognizer: IntentRecognizer) -> None:
    match = recognizer.classify("what is the file count for the movie recommender repo")
    assert match.intent == "repo_file_count"


def test_why_command(recognizer: IntentRecognizer) -> None:
    assert recognizer.classify("why?").intent == "why"


def test_reset_command(recognizer: IntentRecognizer) -> None:
    assert recognizer.classify("start over").intent == "reset"


def test_offline_question(recognizer: IntentRecognizer) -> None:
    assert recognizer.classify("does phase 2 work offline").intent == "offline_status"


def test_unsupported_question(recognizer: IntentRecognizer) -> None:
    match = recognizer.classify("what is the weather in paris tomorrow")
    assert match.intent == "unsupported"
    assert match.confidence < 0.6


def test_empty_question(recognizer: IntentRecognizer) -> None:
    match = recognizer.classify("   ")
    assert match.intent == "unsupported"
