# Phase 2 Design

## Goal

Rebuild the RepoRAG GitHub assistant as an offline, rule-based system that:

- uses no AI API, LLM, or text-generation model,
- never invents an answer,
- explains why it gave an answer,
- imports and indexes additional repositories locally,
- runs fast on a low-resource PC.

Phase 2 is isolated in `phase2/` and does not import Phase 1 code.

## High-level flow

```text
Browser UI (phase2/ui)
        |
        | POST /api/phase2/chat
        v
app.py  (stdlib ThreadingHTTPServer)
        |
        v
DialogueManager  (engine/dialogue.py)
        |-- IntentRecognizer (engine/intent.py)  regex -> TF-IDF cosine
        |-- session state: pending intent, last repo, last answer
        |-- direct fact lookup (engine/kb.py)
        |
        +--> rule question ------------------------------+
        |                                                |
        v                                                v
  Facts used + explanation                     Inference engine
  (engine/explain.py)                          (engine/inference.py)
                                                         |
                                                         v
                                               Proof tree + rules fired
                                                         |
                                                         v
                                               Explanation for "Why?"
```

## Component responsibilities

| Component | File | Responsibility |
|---|---|---|
| Data model | `engine/terms.py` | `Atom`, `Fact`, `Rule`, `ProofNode`, result types |
| Knowledge base | `engine/kb.py` | Load JSON, validate, direct lookups |
| Intent | `engine/intent.py` | Regex, TF-IDF, cosine, fallback |
| Inference | `engine/inference.py` | `unify`, `forward_chain`, `backward_chain` |
| Dialogue | `engine/dialogue.py` | Sessions, follow-ups, direct answers, rule goals, `Why?` |
| Repository import | `engine/repository.py` | URL validation, safe import, indexing, SQLite store, repo queries |
| Explanation | `engine/explain.py` | Format facts and proof trees |
| HTTP + UI | `app.py`, `ui/` | Serve the page and JSON API |

## Why the standard library

The assignment allows Python, NLTK, scikit-learn, and spaCy. Those are valid,
but they cost memory and disk. A potato PC and an offline demo favour:

- no model download,
- no build step,
- instant start,
- low memory.

TF-IDF with cosine similarity is implemented directly in `intent.py` over a few
dozen short examples. It is simple, deterministic, and dependency-free.

## Intent recognition

Three layers, cheapest first:

1. **Regex** for short commands (`help`, `reset`, `why`) and strong question
   shapes. A regex hit returns confidence `1.0`.
2. **TF-IDF cosine** over paraphrased examples. The best score must reach
   `INTENT_THRESHOLD` (in `config.py`).
3. **Fallback** to `unsupported` when the score is too low.

To improve recall, add paraphrases to `knowledge/intents.json`, not to Python
code. To improve precision, raise `INTENT_THRESHOLD`.

## Knowledge base and provenance

Every fact has a `source`. The loader refuses a fact without one. This supports
the "never invent an answer" rule and makes the `Why?` answer auditable.

Repository facts come from a **frozen snapshot** of `data/reporag.db` taken on
2026-12-09. They are deliberately labelled as a snapshot so the assistant does
not imply live GitHub knowledge.

Imported repositories are a separate, additive layer. Their metadata is written
to new `phase2_*` tables in the same database, and their dynamic facts use the
repository's `repo_id` as the first argument. The dialogue selects a
per-repository knowledge base, so dynamic facts cannot leak into the static
snapshot or into another import. The same 18 rules are reused.

## Answer states

`answered`, `follow_up`, `missing`, `unsupported`, `rule_pending`.

Mapped rule questions return `answered` with `YES` or `NO` plus a proof payload.
`rule_pending` is retained only for backward compatibility. For KB-complete
predicates such as `repo_is_indexed`, "not proved" is reported as `NO`; the
answer text still states that no proof was found. Unmapped rule questions return
`unsupported` and never guess.

## Inference contracts (implemented)

`unify(pattern, fact, subst) -> dict | None`
: Return a new substitution that makes the two atoms equal, or `None`.

`forward_chain(facts, rules, max_iterations, max_facts) -> ForwardResult`
: Fire every satisfiable rule until a fixed point or a safety limit.
  Return derived facts and fired rule IDs.

`backward_chain(goal, facts, rules, subst, max_depth, visited) -> InferenceResult`
: Prove the goal recursively. Return status, bindings, proof tree, fired rules,
  and missing facts. Guard against cycles with `visited` or `max_depth`.

All three functions are implemented, `ENGINE_READY = True`, and
`engine/dialogue.py` maps recognised yes/no questions to inference goals. The
18 rules live in `knowledge/rules.json`; see `docs/RULE_PLANNING.md`.

## Safety limits

- Request bodies capped at 64 KB.
- `forward_chain` receives `max_iterations` and `max_facts`.
- `backward_chain` receives `max_depth` and `visited`.
- Import caps file count, per-file size, total size, ZIP entry count, and clone
  time.
- These limits protect the demo from accidental infinite loops and oversized
  repositories.

## Repository import design

Import is a background job so the UI can show progress:

```text
POST /api/phase2/repositories/import
        |
        v
ImportJobManager.submit()  -- synchronous validation only
        |
        v (worker thread)
git clone | copy folder | extract ZIP
        |
        v
Indexer: walk tree -> exclusions -> read text -> symbols/dependencies
        |
        v
SQLite: phase2_repositories, phase2_files, phase2_symbols, phase2_dependencies
        |
        v
Dynamic KnowledgeBase keyed by repo_id
```

Safety choices:

- Git is invoked with an argument list and `shell=False`; prompts are disabled.
- Only public `https://github.com/<owner>/<repo>` URLs are accepted.
- Folder import is read-only; ZIP extraction rejects absolute and `..` paths.
- Binaries, VCS folders, dependency folders, virtualenvs, build output, caches,
  `.env` files, and secret-looking content are excluded or withheld.
- Duplicate imports are rejected; deletion removes only that repository's rows.

Query handlers (`structure`, `list_directory`, `find_files`, `explain_file`,
`find_symbols`, `architecture`, `dependencies`) answer from indexed evidence and
return `missing` with an explicit refusal when evidence is absent.

## Network boundary

Phase 2 has one narrow network boundary: `git clone` for a GitHub import.
Everything else — local folder/ZIP import, indexing, chat, proofs, and all
queries — uses local data only. `test_offline.py` enforces the absence of HTTP
client imports and calls; Git is an external executable, not an HTTP client.

## Phase 1 relationship

Phase 1 stays on port `8000` and is untouched. Phase 2 runs on port `8001` with
its own UI. This keeps the Phase 1 demo stable and makes the distinction between
the two systems obvious to a marker.
