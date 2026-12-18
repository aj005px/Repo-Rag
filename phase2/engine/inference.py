"""Phase 2 inference engine.

This module implements the three functions required by the assignment:

- ``unify()``         : match a pattern atom against a fact atom
- ``forward_chain()`` : derive every fact that follows from the rules
- ``backward_chain()``: prove a goal and build a proof tree

The implementation uses only the Python standard library. It is deliberately
simple so that every step can be explained in a viva.

AI-assistance declaration
-------------------------
Per the updated faculty guidance, AI assistance was used to implement these
functions. See ``phase2/docs/AI_ASSISTANCE_DECLARATION.md``. The report must
include an accurate declaration.
"""

from typing import Dict, List, Optional, Sequence, Set, Tuple

from phase2.engine.terms import (
    Atom,
    Fact,
    ForwardResult,
    InferenceResult,
    ProofNode,
    Rule,
    Value,
    is_variable,
)

# The engine is implemented and ready for dialogue integration.
ENGINE_READY = True


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _substitute_atom(atom: Atom, subst: Dict[str, Value]) -> Atom:
    """Apply a substitution to every argument of an atom.

    Variables are resolved through chains, so ``{?a: ?b, ?b: "x"}`` turns
    ``?a`` into ``"x"``. Unknown variables are left unchanged.
    """
    new_args: List[Value] = []
    for arg in atom.args:
        value = arg
        seen: Set[str] = set()
        while is_variable(value) and value in subst and value not in seen:
            seen.add(str(value))
            value = subst[value]
        new_args.append(value)
    return Atom(atom.predicate, tuple(new_args))


def _atom_key(atom: Atom) -> Tuple:
    """Return a hashable key used to detect duplicate facts and cycles."""
    return (atom.predicate, atom.args)


def _resolve_value(value: Value, subst: Dict[str, Value]) -> Value:
    """Follow variable bindings until a constant or an unbound variable."""
    seen: Set[str] = set()
    while is_variable(value) and value in subst and value not in seen:
        seen.add(str(value))
        value = subst[value]
    return value


def _collect_facts_used(node: ProofNode) -> List[str]:
    """Walk a proof tree and collect the fact IDs used at its leaves."""
    used: List[str] = []
    if node.rule_id is None and node.note.startswith("fact:"):
        fact_id = node.note.split(":", 1)[1]
        if fact_id not in used:
            used.append(fact_id)
    for child in node.children:
        for fact_id in _collect_facts_used(child):
            if fact_id not in used:
                used.append(fact_id)
    return used


def _collect_rules_used(node: ProofNode) -> List[str]:
    """Walk a proof tree and collect every rule ID that fired."""
    rules: List[str] = []
    if node.rule_id and node.rule_id not in rules:
        rules.append(node.rule_id)
    for child in node.children:
        for rule_id in _collect_rules_used(child):
            if rule_id not in rules:
                rules.append(rule_id)
    return rules


# ---------------------------------------------------------------------------
# 1) Unification
# ---------------------------------------------------------------------------

def unify(
    pattern: Atom,
    fact: Atom,
    subst: Optional[Dict[str, Value]] = None,
) -> Optional[Dict[str, Value]]:
    """Return a substitution that makes ``pattern`` equal to ``fact``.

    The function copies the incoming substitution, checks the predicate and
    argument count, then compares arguments one by one. Variables bind to
    values; bound variables must stay consistent. It returns ``None`` when the
    atoms cannot match.
    """
    current: Dict[str, Value] = dict(subst or {})

    if pattern.predicate != fact.predicate:
        return None
    if len(pattern.args) != len(fact.args):
        return None

    for p_arg, f_arg in zip(pattern.args, fact.args):
        # Resolve variables that are already bound. The helper also guards
        # against malformed cyclic substitutions such as {?a: ?b, ?b: ?a}.
        p_arg = _resolve_value(p_arg, current)
        f_arg = _resolve_value(f_arg, current)

        if p_arg == f_arg:
            continue

        # Bind an unbound pattern variable.
        if is_variable(p_arg):
            current[p_arg] = f_arg
            continue

        # Bind an unbound fact variable. This makes the function symmetric and
        # lets rules be compared in either direction.
        if is_variable(f_arg):
            current[f_arg] = p_arg
            continue

        # Two different constants cannot match.
        return None

    return current


# ---------------------------------------------------------------------------
# 2) Forward chaining
# ---------------------------------------------------------------------------

def _match_body(
    body: Sequence[Atom],
    facts: Sequence[Fact],
    subst: Dict[str, Value],
) -> List[Dict[str, Value]]:
    """Return every substitution that satisfies all atoms in ``body``.

    This is a recursive AND-search: match the first condition against every
    fact, then recursively satisfy the remaining conditions with the bindings
    learned so far.
    """
    if not body:
        return [dict(subst)]

    first = body[0]
    rest = body[1:]
    results: List[Dict[str, Value]] = []

    for fact in facts:
        new_subst = unify(first, fact.atom, subst)
        if new_subst is None:
            continue
        results.extend(_match_body(rest, facts, new_subst))

    return results


def forward_chain(
    facts: Sequence[Fact],
    rules: Sequence[Rule],
    max_iterations: int = 100,
    max_facts: int = 10000,
) -> ForwardResult:
    """Derive every fact that follows from the known facts and rules.

    The outer loop runs until a full pass adds no new fact (a fixed point) or a
    safety limit is reached. Each pass tries every rule against all known facts.
    """
    known: List[Fact] = list(facts)
    known_keys: Set[Tuple] = {_atom_key(f.atom) for f in known}
    derived: List[Fact] = []
    rules_fired: List[str] = []
    iterations = 0
    derived_counter = 0

    for _ in range(max_iterations):
        iterations += 1
        new_fact_added = False

        for rule in rules:
            matches = _match_body(rule.body, known, {})

            for subst in matches:
                conclusion = _substitute_atom(rule.head, subst)

                # A safe rule produces a ground conclusion.
                if any(is_variable(arg) for arg in conclusion.args):
                    continue

                key = _atom_key(conclusion)
                if key in known_keys:
                    continue

                if rule.id not in rules_fired:
                    rules_fired.append(rule.id)

                derived_counter += 1
                new_fact = Fact(
                    id=f"D{derived_counter}_{rule.id}",
                    atom=conclusion,
                    source=f"derived by rule {rule.id}",
                    text=str(conclusion),
                )
                known.append(new_fact)
                known_keys.add(key)
                derived.append(new_fact)
                new_fact_added = True

                if len(known) >= max_facts:
                    return ForwardResult(
                        derived_facts=derived,
                        rules_fired=rules_fired,
                        iterations=iterations,
                    )

        if not new_fact_added:
            break

    return ForwardResult(
        derived_facts=derived,
        rules_fired=rules_fired,
        iterations=iterations,
    )


# ---------------------------------------------------------------------------
# 3) Backward chaining
# ---------------------------------------------------------------------------

def backward_chain(
    goal: Atom,
    facts: Sequence[Fact],
    rules: Sequence[Rule],
    subst: Optional[Dict[str, Value]] = None,
    max_depth: int = 100,
    visited: Optional[Sequence[str]] = None,
) -> InferenceResult:
    """Prove ``goal`` by working backwards from rules to facts.

    The function first tries a direct fact match. If none match, it tries every
    rule whose head unifies with the goal and recursively proves the rule body.
    A proof tree records rules, facts, and substitutions.
    """
    current_subst: Dict[str, Value] = dict(subst or {})
    seen: Set[Tuple] = set(visited or ())

    if max_depth <= 0:
        return InferenceResult(
            status="unknown",
            goal=goal,
            bindings=current_subst,
            missing=[str(goal)],
            message="Depth limit reached while proving the goal.",
        )

    active_goal = _substitute_atom(goal, current_subst)
    goal_key = _atom_key(active_goal)

    if goal_key in seen:
        return InferenceResult(
            status="unknown",
            goal=active_goal,
            bindings=current_subst,
            missing=[str(active_goal)],
            message="Cycle detected while proving the goal.",
        )

    seen.add(goal_key)
    next_seen = tuple(seen)

    # Case 1: direct fact.
    for fact in facts:
        new_subst = unify(active_goal, fact.atom, current_subst)
        if new_subst is None:
            continue

        proof = ProofNode(
            atom=_substitute_atom(active_goal, new_subst),
            rule_id=None,
            children=[],
            substitution=new_subst,
            note=f"fact:{fact.id}",
        )
        return InferenceResult(
            status="proved",
            goal=active_goal,
            bindings=new_subst,
            proof=proof,
            facts_used=[fact.id],
            message="Goal matched a knowledge-base fact.",
        )

    # Case 2: rule.
    all_missing: List[str] = []

    for rule in rules:
        head_subst = unify(rule.head, active_goal, current_subst)
        if head_subst is None:
            continue

        accumulated = dict(head_subst)
        children: List[ProofNode] = []
        branch_failed = False
        branch_missing: List[str] = []

        for condition in rule.body:
            instantiated = _substitute_atom(condition, accumulated)
            child = backward_chain(
                instantiated,
                facts,
                rules,
                accumulated,
                max_depth - 1,
                next_seen,
            )

            if child.status != "proved":
                branch_failed = True
                branch_missing.extend(child.missing or [str(instantiated)])
                break

            # Only propagate bindings for variables that belong to this
            # condition. Internal variables created while proving the child
            # (for example ?provider inside rule R03) must not leak into the
            # next sibling condition.
            for variable in instantiated.args:
                if is_variable(variable) and variable in child.bindings:
                    accumulated[variable] = _resolve_value(variable, child.bindings)

            if child.proof:
                children.append(child.proof)

        if branch_failed:
            for item in branch_missing:
                if item not in all_missing:
                    all_missing.append(item)
            continue

        final_atom = _substitute_atom(active_goal, accumulated)
        proof = ProofNode(
            atom=final_atom,
            rule_id=rule.id,
            children=children,
            substitution=accumulated,
            note=rule.explanation,
        )
        return InferenceResult(
            status="proved",
            goal=active_goal,
            bindings=accumulated,
            proof=proof,
            rules_fired=_collect_rules_used(proof),
            facts_used=_collect_facts_used(proof),
            message=f"Goal proved with rule {rule.id}.",
        )

    # Case 3: no proof.
    if all_missing:
        return InferenceResult(
            status="missing",
            goal=active_goal,
            bindings=current_subst,
            missing=all_missing,
            message="Some conditions could not be proved from the knowledge base.",
        )

    return InferenceResult(
        status="unknown",
        goal=active_goal,
        bindings=current_subst,
        missing=[],
        message="No fact or rule can prove this goal.",
    )


# ---------------------------------------------------------------------------
# Status
# ---------------------------------------------------------------------------

def engine_status() -> Dict[str, object]:
    """Return a small status object for the UI and health endpoint."""
    return {
        "ready": ENGINE_READY,
        "functions": {
            "unify": "implemented" if _is_implemented(unify) else "stub",
            "forward_chain": "implemented" if _is_implemented(forward_chain) else "stub",
            "backward_chain": "implemented" if _is_implemented(backward_chain) else "stub",
        },
    }


def _is_implemented(function) -> bool:
    """Best-effort display check, never used for inference."""
    code = getattr(function, "__code__", None)
    if code is None:
        return True
    return "NotImplementedError" not in code.co_names
