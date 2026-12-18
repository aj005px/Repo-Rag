"""Turn facts and proof trees into readable explanations.

This module only formats data. It does not decide whether an answer is true.
"""

from typing import Sequence

from phase2.engine.terms import Fact, InferenceResult, ProofNode


def explain_facts(facts: Sequence[Fact]) -> str:
    """Explain a direct fact lookup."""
    if not facts:
        return "No knowledge-base fact supports this answer."

    lines = ["This answer comes from the following knowledge-base fact(s):"]
    for fact in facts:
        lines.append(f"- {fact.text} [fact {fact.id}]")
        lines.append(f"  Source: {fact.source}")
    lines.append("No inference rule was used for this answer.")
    return "\n".join(lines)


def explain_result(result: InferenceResult) -> str:
    """Explain the result returned by :func:`backward_chain`."""
    if result.status == "proved":
        lines = [f"The goal {result.goal} is PROVED."]
        if result.bindings:
            lines.append(f"Substitution: {result.bindings}")
        if result.rules_fired:
            lines.append(f"Rules fired: {', '.join(result.rules_fired)}")
        if result.proof:
            lines.append("")
            lines.append("Proof tree:")
            lines.extend(_render_proof(result.proof, indent=2))
        return "\n".join(lines)

    if result.status == "disproved":
        return f"The goal {result.goal} is DISPROVED by the knowledge base."

    if result.status == "missing":
        missing = ", ".join(result.missing) if result.missing else "required facts"
        return f"I cannot prove {result.goal}. Missing information: {missing}."

    return f"I cannot prove {result.goal} from the current facts and rules."


def _render_proof(node: ProofNode, indent: int = 0) -> list:
    prefix = " " * indent
    if node.rule_id:
        line = f"{prefix}- {node.atom}  [by rule {node.rule_id}]"
    else:
        line = f"{prefix}- {node.atom}  [fact]"
    if node.substitution:
        line += f"  substitution={node.substitution}"
    if node.note:
        line += f"  note={node.note}"
    lines = [line]
    for child in node.children:
        lines.extend(_render_proof(child, indent + 2))
    return lines
