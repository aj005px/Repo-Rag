"""Unit tests for ``forward_chain()``.

These tests use a tiny, disposable rule set built inside the test. They do not
touch the domain knowledge files, so they are safe to run at any time.
"""

import pytest

from phase2.engine.inference import forward_chain
from phase2.engine.terms import Atom, Fact, Rule


def call_forward(facts, rules):
    try:
        return forward_chain(facts, rules)
    except NotImplementedError:
        pytest.skip("forward_chain() is not implemented yet (student task)")


def fact(fid: str, predicate: str, *args) -> Fact:
    return Fact(fid, Atom(predicate, args), "test", f"test fact {fid}")


def rule(rid: str, head, body) -> Rule:
    return Rule(
        rid,
        Atom(head[0], tuple(head[1:])),
        tuple(Atom(item[0], tuple(item[1:])) for item in body),
        "test rule",
    )


def test_single_rule_fires() -> None:
    facts = [fact("F1", "parent", "a", "b")]
    rules = [rule("R1", ("ancestor", "?x", "?y"), [("parent", "?x", "?y")])]
    result = call_forward(facts, rules)
    derived = {tuple(f.atom.args) for f in result.derived_facts if f.atom.predicate == "ancestor"}
    assert ("a", "b") in derived
    assert "R1" in result.rules_fired


def test_transitive_rule_reaches_fixed_point() -> None:
    facts = [
        fact("F1", "parent", "a", "b"),
        fact("F2", "parent", "b", "c"),
        fact("F3", "parent", "c", "d"),
    ]
    rules = [
        rule("R1", ("ancestor", "?x", "?y"), [("parent", "?x", "?y")]),
        rule(
            "R2",
            ("ancestor", "?x", "?z"),
            [("parent", "?x", "?y"), ("ancestor", "?y", "?z")],
        ),
    ]
    result = call_forward(facts, rules)
    derived = {tuple(f.atom.args) for f in result.derived_facts if f.atom.predicate == "ancestor"}
    assert ("a", "d") in derived


def test_no_rule_produces_nothing() -> None:
    facts = [fact("F1", "p", "a")]
    result = call_forward(facts, [])
    assert result.derived_facts == []


def test_cycle_terminates() -> None:
    facts = [fact("F1", "edge", "a", "b")]
    rules = [
        rule("R1", ("edge", "?y", "?x"), [("edge", "?x", "?y")]),
    ]
    result = call_forward(facts, rules)
    # The rule must terminate and must not loop forever.
    assert result.iterations <= 100
