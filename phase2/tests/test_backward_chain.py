"""Unit tests for ``backward_chain()``.

These tests use a tiny, disposable rule set built inside the test. They do not
touch the domain knowledge files.
"""

import pytest

from phase2.engine.inference import backward_chain
from phase2.engine.terms import Atom, Fact, Rule


def call_backward(goal, facts, rules):
    try:
        return backward_chain(goal, facts, rules)
    except NotImplementedError:
        pytest.skip("backward_chain() is not implemented yet (student task)")


def fact(fid: str, predicate: str, *args) -> Fact:
    return Fact(fid, Atom(predicate, args), "test", f"test fact {fid}")


def rule(rid: str, head, body) -> Rule:
    return Rule(
        rid,
        Atom(head[0], tuple(head[1:])),
        tuple(Atom(item[0], tuple(item[1:])) for item in body),
        "test rule",
    )


def test_proves_direct_fact() -> None:
    facts = [fact("F1", "has", "a")]
    result = call_backward(Atom("has", ("a",)), facts, [])
    assert result.status == "proved"
    assert result.proof is not None


def test_proves_via_rule() -> None:
    facts = [fact("F1", "parent", "a", "b")]
    rules = [rule("R1", ("ancestor", "?x", "?y"), [("parent", "?x", "?y")])]
    result = call_backward(Atom("ancestor", ("a", "?who")), facts, rules)
    assert result.status == "proved"
    assert "R1" in result.rules_fired
    assert result.bindings.get("?who") == "b"


def test_fails_when_no_proof() -> None:
    result = call_backward(Atom("has", ("a",)), [], [])
    assert result.status != "proved"


def test_proof_contains_substitution() -> None:
    facts = [fact("F1", "color", "sky", "blue")]
    result = call_backward(Atom("color", ("sky", "?c")), facts, [])
    assert result.status == "proved"
    assert result.bindings.get("?c") == "blue"


def test_depth_limit_prevents_infinite_loop() -> None:
    facts = [fact("F1", "seed", "a")]
    rules = [
        rule("R1", ("loop", "?x"), [("loop", "?x")]),
    ]
    result = call_backward(Atom("loop", ("a",)), facts, rules)
    assert result.status != "proved"
