"""Data structures shared by the Phase 2 knowledge base and inference engine.

This module only stores data. The inference algorithms live in
:mod:`phase2.engine.inference`; keeping the data model separate makes both the
engine and the knowledge base easier to test.
"""

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple, Union

Value = Union[str, int, float]


def is_variable(value: Any) -> bool:
    """Return True when a value uses the Phase 2 variable syntax, e.g. ``?x``."""
    return isinstance(value, str) and value.startswith("?") and len(value) > 1


def _coerce_args(args: Any) -> Tuple[Value, ...]:
    if args is None:
        return ()
    if not isinstance(args, (list, tuple)):
        raise ValueError("Atom arguments must be a list or tuple")
    return tuple(args)


@dataclass(frozen=True)
class Atom:
    """A predicate and its arguments, e.g. ``repo_file_count('repo', 3)``."""

    predicate: str
    args: Tuple[Value, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.predicate, str) or not self.predicate:
            raise ValueError("Atom predicate must be a non-empty string")
        object.__setattr__(self, "args", _coerce_args(self.args))

    def __str__(self) -> str:
        if not self.args:
            return self.predicate
        rendered = ", ".join(repr(arg) for arg in self.args)
        return f"{self.predicate}({rendered})"

    def to_json(self) -> List[Any]:
        return [self.predicate, *self.args]

    @classmethod
    def from_json(cls, data: Any) -> "Atom":
        if not isinstance(data, (list, tuple)) or not data:
            raise ValueError(f"Invalid atom: {data!r}")
        return cls(str(data[0]), tuple(data[1:]))


@dataclass(frozen=True)
class Fact:
    """A ground fact from the knowledge base."""

    id: str
    atom: Atom
    source: str
    text: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "atom": self.atom.to_json(),
            "source": self.source,
            "text": self.text,
        }

    @classmethod
    def from_json(cls, data: Dict[str, Any]) -> "Fact":
        return cls(
            id=str(data["id"]),
            atom=Atom.from_json(data["atom"]),
            source=str(data.get("source", "")),
            text=str(data.get("text", "")),
        )


@dataclass(frozen=True)
class Rule:
    """An IF-THEN rule written by the student.

    ``head`` is the conclusion. ``body`` contains every condition that must be
    true. Variables use the ``?name`` syntax.
    """

    id: str
    head: Atom
    body: Tuple[Atom, ...]
    explanation: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "head": self.head.to_json(),
            "body": [atom.to_json() for atom in self.body],
            "explanation": self.explanation,
        }

    @classmethod
    def from_json(cls, data: Dict[str, Any]) -> "Rule":
        body = data.get("body", [])
        if not isinstance(body, (list, tuple)):
            raise ValueError("Rule body must be a list")
        return cls(
            id=str(data["id"]),
            head=Atom.from_json(data["head"]),
            body=tuple(Atom.from_json(item) for item in body),
            explanation=str(data.get("explanation", "")),
        )


@dataclass
class ProofNode:
    """A node in a proof tree.

    The student's ``backward_chain`` can build these nodes. ``explain.py``
    turns them into readable text.
    """

    atom: Atom
    rule_id: Optional[str] = None
    children: List["ProofNode"] = field(default_factory=list)
    substitution: Dict[str, Value] = field(default_factory=dict)
    note: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "atom": self.atom.to_json(),
            "rule_id": self.rule_id,
            "children": [child.to_dict() for child in self.children],
            "substitution": dict(self.substitution),
            "note": self.note,
        }


@dataclass
class ForwardResult:
    """The result returned by the student's forward chaining function."""

    derived_facts: List[Fact] = field(default_factory=list)
    rules_fired: List[str] = field(default_factory=list)
    iterations: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "derived_facts": [fact.to_dict() for fact in self.derived_facts],
            "rules_fired": list(self.rules_fired),
            "iterations": self.iterations,
        }


@dataclass
class InferenceResult:
    """The result returned by the student's backward chaining function.

    Suggested status values:

    - ``proved``: facts and rules prove the goal.
    - ``disproved``: an explicit negative fact/rule proves the goal false.
    - ``missing``: required information is absent; ask a follow-up question.
    - ``unknown``: no proof was found and the domain is not closed-world.
    """

    status: str
    goal: Optional[Atom] = None
    bindings: Dict[str, Value] = field(default_factory=dict)
    proof: Optional[ProofNode] = None
    rules_fired: List[str] = field(default_factory=list)
    facts_used: List[str] = field(default_factory=list)
    missing: List[str] = field(default_factory=list)
    message: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status,
            "goal": self.goal.to_json() if self.goal else None,
            "bindings": dict(self.bindings),
            "proof": self.proof.to_dict() if self.proof else None,
            "rules_fired": list(self.rules_fired),
            "facts_used": list(self.facts_used),
            "missing": list(self.missing),
            "message": self.message,
        }
