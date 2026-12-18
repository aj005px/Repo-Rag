"""Lightweight intent recognition.

The recognizer uses three layers, from cheapest to most flexible:

1. Regular expressions for short commands and clear question shapes.
2. TF-IDF with cosine similarity over a small set of intent examples.
3. A safe "unsupported" fallback when the best score is too low.

It uses only the Python standard library. No model, download or network call is
needed.
"""

import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from phase2.config import INTENT_THRESHOLD

TOKEN_RE = re.compile(r"[a-z0-9]+(?:[-_][a-z0-9]+)?")
STOPWORDS = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "by",
    "can",
    "could",
    "do",
    "does",
    "for",
    "from",
    "give",
    "has",
    "have",
    "how",
    "i",
    "in",
    "is",
    "it",
    "me",
    "much",
    "many",
    "of",
    "on",
    "or",
    "please",
    "show",
    "tell",
    "the",
    "to",
    "was",
    "were",
    "what",
    "which",
    "who",
    "with",
    "would",
    "you",
}


def tokenize(text: str) -> List[str]:
    tokens = TOKEN_RE.findall(text.lower())
    return [token for token in tokens if token not in STOPWORDS and len(token) > 1]


@dataclass(frozen=True)
class IntentDefinition:
    name: str
    examples: Tuple[str, ...]
    patterns: Tuple[re.Pattern, ...]


@dataclass(frozen=True)
class IntentMatch:
    intent: str
    confidence: float
    method: str

    def to_dict(self) -> Dict[str, object]:
        return {
            "intent": self.intent,
            "confidence": round(self.confidence, 4),
            "method": self.method,
        }


class TfidfIndex:
    """A tiny TF-IDF cosine index. Small enough to start instantly."""

    def __init__(self, documents: Sequence[Tuple[str, str]]):
        self.labels: List[str] = []
        self.vectors: List[Dict[str, float]] = []
        self.idf: Dict[str, float] = {}

        tokenized = [(label, tokenize(text)) for label, text in documents]
        document_count = max(len(tokenized), 1)
        document_frequency: Dict[str, int] = {}
        for _, tokens in tokenized:
            for token in set(tokens):
                document_frequency[token] = document_frequency.get(token, 0) + 1

        self.idf = {
            token: math.log((1.0 + document_count) / (1.0 + frequency)) + 1.0
            for token, frequency in document_frequency.items()
        }

        for label, tokens in tokenized:
            self.labels.append(label)
            self.vectors.append(self._vectorize(tokens))

    def _vectorize(self, tokens: Iterable[str]) -> Dict[str, float]:
        counts: Dict[str, int] = {}
        for token in tokens:
            counts[token] = counts.get(token, 0) + 1
        vector = {
            token: count * self.idf[token]
            for token, count in counts.items()
            if token in self.idf
        }
        norm = math.sqrt(sum(value * value for value in vector.values()))
        if norm == 0.0:
            return {}
        return {token: value / norm for token, value in vector.items()}

    @staticmethod
    def _cosine(left: Dict[str, float], right: Dict[str, float]) -> float:
        if not left or not right:
            return 0.0
        if len(left) > len(right):
            left, right = right, left
        return sum(value * right.get(token, 0.0) for token, value in left.items())

    def score(self, text: str) -> Tuple[str, float]:
        query = self._vectorize(tokenize(text))
        best_label = "unsupported"
        best_score = 0.0
        for label, vector in zip(self.labels, self.vectors):
            score = self._cosine(query, vector)
            if score > best_score:
                best_label = label
                best_score = score
        return best_label, best_score


class IntentRecognizer:
    def __init__(self, path: Path, threshold: float = INTENT_THRESHOLD):
        self.threshold = threshold
        self.intents = self._load(path)
        documents: List[Tuple[str, str]] = []
        for intent in self.intents:
            for example in intent.examples:
                documents.append((intent.name, example))
        self.index = TfidfIndex(documents)

    @staticmethod
    def _load(path: Path) -> List[IntentDefinition]:
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        intents: List[IntentDefinition] = []
        for item in data.get("intents", []):
            patterns = tuple(
                re.compile(pattern, re.IGNORECASE) for pattern in item.get("patterns", [])
            )
            intents.append(
                IntentDefinition(
                    name=str(item["name"]),
                    examples=tuple(str(example) for example in item.get("examples", [])),
                    patterns=patterns,
                )
            )
        return intents

    def classify(self, text: str) -> IntentMatch:
        normalized = " ".join(text.lower().split())
        if not normalized:
            return IntentMatch("unsupported", 0.0, "empty")

        # Regex rules are checked first so short commands behave predictably.
        for intent in self.intents:
            for pattern in intent.patterns:
                if pattern.search(normalized):
                    return IntentMatch(intent.name, 1.0, "regex")

        label, score = self.index.score(text)
        if score >= self.threshold:
            return IntentMatch(label, score, "tfidf")
        return IntentMatch("unsupported", score, "fallback")

    def names(self) -> List[str]:
        return [intent.name for intent in self.intents]
