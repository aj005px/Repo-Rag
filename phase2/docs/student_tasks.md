# Phase 2 — Implementation Record

This file now records what is implemented. It replaces the earlier student-task
checklist. See `docs/AI_ASSISTANCE_DECLARATION.md` for how AI assistance was used.

## 1. Inference engine — implemented

File: `engine/inference.py`

### `unify(pattern, fact, subst=None)`
- Copies the substitution so the caller's dict is not mutated.
- Checks predicate and argument count.
- Resolves bound variables through chains.
- Binds unbound variables symmetrically.
- Returns `None` on constant mismatch or arity mismatch.

### `forward_chain(facts, rules, max_iterations=100, max_facts=10000)`
- Uses `_match_body()` for a recursive AND-search over each rule body.
- Applies substitutions to rule heads.
- Skips unsafe or duplicate conclusions.
- Tracks `rules_fired`, `iterations`, and derived facts.
- Stops at a fixed point or a safety limit.

### `backward_chain(goal, facts, rules, subst=None, max_depth=100, visited=None)`
- Tries direct facts first.
- Then tries rule heads and recursively proves every body condition.
- Builds a `ProofNode` tree with substitutions and explanations.
- Projects child bindings back to the parent condition to prevent variable
  leakage between sibling conditions.
- Guards against cycles with `visited` and against runaway recursion with
  `max_depth`.

`ENGINE_READY = True` and `engine_status()` reports all three functions as
implemented.

## 2. Domain rules — implemented

File: `knowledge/rules.json`

18 rules (R01–R18) are implemented and grounded in the 84 verified facts. The
full table is in `docs/RULE_PLANNING.md`.

The loader in `engine/kb.py` rejects:

- duplicate rule IDs;
- rules with no body;
- unsafe head variables that do not appear in the body;
- facts without a source or text.

## 3. Dialogue integration — implemented

File: `engine/dialogue.py`

- `_parse_rule_question()` maps clear yes/no questions to inference goals.
- `_answer_rule_request()` runs `backward_chain` and returns YES/NO with
  `rules_fired`, `facts_used`, `proof`, `proof_text`, `goal`, and `bindings`.
- Missing repositories produce a `follow_up` question; the next message can be a
  number or a repository name.
- `Why?` returns the stored proof tree.
- Unmapped rule questions return `unsupported` and never guess.
- Threshold policies handle "large" and "many chunks".
- An optional `RepositoryManager` enables dynamic repository intents and
  per-repository knowledge bases. With no manager, the original frozen-snapshot
  behaviour is unchanged.

## 4. Dynamic repository import — implemented

File: `engine/repository.py` (wired through `app.py`, `dialogue.py`, and the UI)

- **URL import**: validates public GitHub HTTPS URLs, then runs
  `git clone --depth 1 --single-branch --no-tags` with an argument list,
  `shell=False`, and `GIT_TERMINAL_PROMPT=0`.
- **Local folder / ZIP import**: fully offline; ZIP extraction rejects absolute
  and `..` paths.
- **Indexing**: directory structure, languages/extensions, README and source
  content, symbols, and dependency manifests. `.git`, dependency folders,
  virtualenvs, build output, caches, binaries, `.env`, and secret-looking
  content are excluded or withheld.
- **Storage**: new `phase2_*` tables in `data/reporag.db`; Phase 1 untouched.
- **Isolation**: dynamic facts keyed by `repo_id`; the same 18 rules are reused.
- **Queries**: structure, directory listing, file search, file explanation,
  symbol search, architecture summary, dependencies.
- **Jobs/API**: background import jobs with progress polling, list/detail/delete
  endpoints, and an import panel in the UI.

## 5. Tests — passing

```bash
# Phase 2
backend/.venv/bin/python -m pytest phase2/tests -q
# 149 passed

# Phase 1 (unchanged)
cd backend && .venv/bin/python -m pytest app/tests/test_github.py -q
# 3 passed
```

Phase 2 tests cover:

- unification, forward chaining, backward chaining;
- all 18 rules against the real knowledge base;
- recursive proofs and negative queries;
- dialogue YES/NO/follow-up/Why flows;
- the offline/no-network guard;
- URL validation, folder/ZIP import, exclusions, limits, secret withholding,
  persistence, multiple-repo isolation, dynamic proofs, query handlers,
  background jobs, and HTTP endpoints.

## 6. Report items still to prepare

The assignment report still needs:

- proof trees for three queries (at least one YES and one NO) — use the real
  examples in `docs/VIVA_PREPARATION.md`;
- forward and backward chaining trees for the same three queries;
- a resolution/CNF proof;
- a 10-query comparison table (Phase 1 vs Phase 2);
- the AI-use declaration from `docs/AI_ASSISTANCE_DECLARATION.md`;
- any written faculty clarification about AI assistance.

Templates: `docs/proof_trees_TEMPLATE.md` and `docs/comparison_TEMPLATE.md`.
