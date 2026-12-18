"""Unit tests for ``unify()``.

These tests exercise constant matching, variable binding, chained bindings,
and failure cases.
"""

import pytest

from phase2.engine.inference import unify
from phase2.engine.terms import Atom


def call_unify(pattern: Atom, fact: Atom, subst=None):
    try:
        return unify(pattern, fact, subst)
    except NotImplementedError:
        pytest.skip("unify() is not implemented yet (student task)")


def test_identical_constants_unify() -> None:
    result = call_unify(Atom("repo", ("a",)), Atom("repo", ("a",)))
    assert result is not None


def test_different_constants_do_not_unify() -> None:
    result = call_unify(Atom("repo", ("a",)), Atom("repo", ("b",)))
    assert result is None


def test_variable_binds_to_constant() -> None:
    result = call_unify(Atom("repo", ("?x",)), Atom("repo", ("a",)))
    assert result == {"?x": "a"}


def test_same_variable_twice_requires_equal_values() -> None:
    assert call_unify(Atom("pair", ("?x", "?x")), Atom("pair", ("a", "a"))) is not None
    assert call_unify(Atom("pair", ("?x", "?x")), Atom("pair", ("a", "b"))) is None


def test_existing_substitution_is_respected() -> None:
    result = call_unify(
        Atom("repo", ("?x",)),
        Atom("repo", ("a",)),
        {"?x": "b"},
    )
    assert result is None


def test_chained_substitution_is_resolved() -> None:
    result = call_unify(
        Atom("repo", ("?a",)),
        Atom("repo", ("x",)),
        {"?a": "?b", "?b": "x"},
    )
    assert result is not None
    assert result["?a"] == "?b"


def test_cyclic_substitution_does_not_hang() -> None:
    # Malformed input should not loop forever; the exact result is secondary.
    result = call_unify(
        Atom("repo", ("?a",)),
        Atom("repo", ("x",)),
        {"?a": "?b", "?b": "?a"},
    )
    assert result is not None


def test_predicate_must_match() -> None:
    assert call_unify(Atom("repo", ("?x",)), Atom("file", ("a",))) is None
