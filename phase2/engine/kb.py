"""Load and validate the Phase 2 knowledge base.

Facts and rules live in JSON files under ``phase2/knowledge/``. Keeping them
outside this module means the knowledge can be inspected, edited and checked
without touching engine code.
"""

import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from phase2.engine.terms import Atom, Fact, Rule, Value, is_variable


class KnowledgeBaseError(ValueError):
    """Raised when a knowledge file is malformed."""


class KnowledgeBase:
    def __init__(self, facts: Sequence[Fact], rules: Sequence[Rule]):
        self.facts: Tuple[Fact, ...] = tuple(facts)
        self.rules: Tuple[Rule, ...] = tuple(rules)
        self._by_predicate: Dict[str, List[Fact]] = {}
        for fact in self.facts:
            self._by_predicate.setdefault(fact.atom.predicate, []).append(fact)
        self.validate()

    @classmethod
    def from_directory(cls, directory: Path) -> "KnowledgeBase":
        facts_path = directory / "facts.json"
        rules_path = directory / "rules.json"

        facts_data = _load_json(facts_path)
        rules_data = _load_json(rules_path)

        facts = [Fact.from_json(item) for item in facts_data.get("facts", [])]
        rules = [Rule.from_json(item) for item in rules_data.get("rules", [])]
        return cls(facts, rules)

    def validate(self) -> None:
        seen_fact_ids = set()
        for fact in self.facts:
            if fact.id in seen_fact_ids:
                raise KnowledgeBaseError(f"Duplicate fact id: {fact.id}")
            seen_fact_ids.add(fact.id)
            if not fact.source:
                raise KnowledgeBaseError(f"Fact {fact.id} has no source")
            if not fact.text:
                raise KnowledgeBaseError(f"Fact {fact.id} has no text")
            for arg in fact.atom.args:
                if not isinstance(arg, (str, int, float)):
                    raise KnowledgeBaseError(
                        f"Fact {fact.id} has unsupported argument: {arg!r}"
                    )

        seen_rule_ids = set()
        for rule in self.rules:
            if rule.id in seen_rule_ids:
                raise KnowledgeBaseError(f"Duplicate rule id: {rule.id}")
            seen_rule_ids.add(rule.id)
            if not rule.head.predicate:
                raise KnowledgeBaseError(f"Rule {rule.id} has an empty head")
            if not rule.body:
                raise KnowledgeBaseError(
                    f"Rule {rule.id} has no body. Use a fact for unconditional knowledge."
                )
            body_vars = set()
            for atom in rule.body:
                for arg in atom.args:
                    if is_variable(arg):
                        body_vars.add(arg)
            for arg in rule.head.args:
                if is_variable(arg) and arg not in body_vars:
                    raise KnowledgeBaseError(
                        f"Rule {rule.id} has unsafe head variable {arg} "
                        "that does not appear in the body"
                    )

    def all_facts(self, predicate: str) -> List[Fact]:
        return list(self._by_predicate.get(predicate, ()))

    def find_facts(self, predicate: str, *args: Optional[Value]) -> List[Fact]:
        """Return facts that match the predicate and the given arguments.

        ``None`` acts as a wildcard. A shorter argument list acts as a prefix
        match, so ``find_facts("repo_file_count", repo)`` finds the two-argument
        fact ``repo_file_count(repo, 3)``. This is a direct lookup, not
        inference.
        """
        matches: List[Fact] = []
        for fact in self._by_predicate.get(predicate, ()):
            if len(fact.atom.args) < len(args):
                continue
            if all(
                wanted is None or wanted == actual
                for wanted, actual in zip(args, fact.atom.args)
            ):
                matches.append(fact)
        return matches

    def first_fact(self, predicate: str, *args: Optional[Value]) -> Optional[Fact]:
        matches = self.find_facts(predicate, *args)
        return matches[0] if matches else None

    def repositories(self) -> List[str]:
        names = [fact.atom.args[0] for fact in self.all_facts("indexed_repository")]
        return sorted(str(name) for name in names)

    def facts_for_repository(self, repo: str, predicate: str) -> List[Fact]:
        return self.find_facts(predicate, repo, None)

    def summary(self) -> Dict[str, Any]:
        return {
            "facts": len(self.facts),
            "rules": len(self.rules),
            "repositories": self.repositories(),
            "predicates": sorted(self._by_predicate),
        }


def _load_json(path: Path) -> Dict[str, Any]:
    if not path.exists():
        raise KnowledgeBaseError(f"Missing knowledge file: {path}")
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
    except json.JSONDecodeError as exc:
        raise KnowledgeBaseError(f"Invalid JSON in {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise KnowledgeBaseError(f"Top-level JSON value in {path} must be an object")
    return data


def atoms_from_json(items: Iterable[Any]) -> List[Atom]:
    return [Atom.from_json(item) for item in items]
