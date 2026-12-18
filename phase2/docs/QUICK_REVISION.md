# Phase 2 — Quick Revision (Last-Minute Cheat Sheet)

## One-line summary
Phase 2 is an offline, rule-based GitHub assistant. It answers from **84 verified
facts**, **18 IF-THEN rules**, and any repositories you import locally. It proves
YES/NO questions with the three implemented inference functions, and it never
invents an answer.

## Dynamic repository import
- **GitHub URL** → validated `https://github.com/owner/repo`, then
  `git clone --depth 1` (the only network step).
- **Local folder / ZIP** → indexed in place or safely extracted, fully offline.
- Indexed into `data/reporag.db` `phase2_*` tables; facts isolated by `repo_id`
  (`github:owner/repo`, `local:name`, `zip:name`).
- Queries: structure, list directory, find files, explain file, find
  functions/classes, architecture summary, dependencies.
- Safety: `subprocess` list + `shell=False`, `GIT_TERMINAL_PROMPT=0`, URL/path
  validation, ZIP traversal rejection, size/file/entry limits, duplicate
  rejection, `.git`/`node_modules`/venv/build/cache/binary/`.env`/secret
  exclusion.

## Run
```bash
python -m phase2          # http://127.0.0.1:8001
```

## Test
```bash
backend/.venv/bin/python -m pytest phase2/tests -q
cd backend && .venv/bin/python -m pytest app/tests/test_github.py -q
```

## Architecture
```text
UI → app.py → DialogueManager → IntentRecognizer
                              → KnowledgeBase (facts + rules)
                              → unify / forward_chain / backward_chain
                              → explain (proof tree + Why?)
             → RepositoryManager (import, index, SQLite, repo queries)
```

## Three core functions
- `unify(pattern, fact, subst)` → new substitution dict or `None`.
- `forward_chain(facts, rules)` → all derivable facts (data-driven).
- `backward_chain(goal, facts, rules)` → proof tree (goal-driven).

## Unification in one line
"Same predicate, same arity, bind variables consistently."

## Substitution examples
```text
repo_owner(?repo, ?owner)
+ {?repo: "aj005px/raccoon-os", ?owner: "aj005px"}
→ repo_owner("aj005px/raccoon-os", "aj005px")

{?a: ?b, ?b: "x"}  →  ?a resolves to "x"
```

## Forward chaining
Facts → fire rules → add conclusions → repeat until fixed point.
Guards: `max_iterations`, `max_facts`. On the real KB: **2 iterations, 56 derived
facts, all 18 rules fire**.

## Backward chaining
Goal → try facts first → try matching rule heads → prove body recursively →
build proof tree. Guards: `visited`, `max_depth`.

## Binding-propagation rule (the subtle bug)
When a body condition is proved, merge **only the variables that occur in that
condition**. Do not leak internal child-rule variables into the next sibling
condition.

## Proof tree shape
```text
multi_provider_support('RepoRAG')        [R07, {?app: RepoRAG}]
├── provider_supported(...,'Ollama')     [R03]
│   └── uses_provider(...,'Ollama')      [F013]
└── provider_supported(...,'Gemini')     [R03]
    └── uses_provider(...,'Gemini')      [F014]
```

## Recursive proof to remember
```text
repo_is_python('aj005px/Movie-Recommender')      [R17]
└── repo_supports_language(...,'python')         [R16]
    └── repo_language_count(...,'python',1)      [F048]
```

## The 18 rules
| ID | Conclusion | Built from |
|---|---|---|
| R01 | technology_used | uses_technology |
| R02 | capability | has_feature |
| R03 | provider_supported | uses_provider |
| R04 | local_llm_supported | Ollama provider |
| R05 | cloud_llm_supported | Gemini provider |
| R06 | llm_powered | any provider |
| R07 | multi_provider_support | Ollama + Gemini |
| R08 | offline_capable | works_offline |
| R09 | indexing_requires_internet | requires_internet_for_indexing |
| R10 | public_repo_assistant | capability + public-only limitation |
| R11 | manual_reindex_required | reindex limitation |
| R12 | auth_not_supported | no-auth limitation |
| R13 | api_available | exposes_endpoint |
| R14 | repo_is_indexed | indexed_repository |
| R15 | repo_owned_by | repo_owner |
| R16 | repo_supports_language | repo_language_count |
| R17 | repo_is_python | R16 + "python" |
| R18 | repo_is_documented | R16 + "markdown" |

## Answer states
| Status | Meaning |
|---|---|
| `answered` | Fact or proved rule |
| `follow_up` | Missing slot; ask the user |
| `missing` | Understood, but fact absent |
| `unsupported` | Outside the domain or unmapped rule |
| `rule_pending` | Legacy state; not used for mapped rule questions |

## Threshold policies (dialogue, not rule JSON)
- "large" = at least **100** indexed files.
- "many chunks" = at least **100** indexed chunks.
- The supporting `repo_file_count` / `repo_chunk_count` fact is shown in `Why?`.

## Safety rules
- Never fabricate a fact or rule.
- Never guess an unmapped rule question.
- Always show substitutions in a proof.
- `test_offline.py` rejects forbidden imports and network clients.
- Import uses an argument list (`shell=False`); ZIP `..`/absolute paths are
  rejected; excluded folders and secret-looking files are not indexed.

## Phase 1 vs Phase 2
| Phase 1 RAG | Phase 2 rules |
|---|---|
| Chunks + embeddings | Facts + IF-THEN rules |
| LLM generates | Engine proves |
| Can hallucinate | Never invents |
| Needs internet for indexing | Static KB offline; GitHub import uses `git clone` once, local import offline |
| Citations | Proof tree |

## Numbers to remember
- **84** verified facts.
- **18** implemented rules.
- **149** Phase 2 tests passing (54 of them for dynamic repository import).
- **3** Phase 1 tests passing.
- Forward chaining: **56** derived facts in **2** passes.
- Port **8001** (Phase 2), port **8000** (Phase 1).

## Demo order (10 minutes)
1. Phase 1 vs Phase 2 boundary.
2. Disconnect network, start Phase 2.
3. Direct fact question.
4. YES rule + `Why?` (R07/R03/F013/F014).
5. Recursive YES (R17 → R16 → F048).
6. NO case ("raccoon-os large" = 1 < 100).
7. Unsupported / unmapped rule refusal.
8. Import a local folder, then ask structure/file questions.
9. Open `facts.json` and `rules.json`.
10. Run tests.
11. Trace one `unify` call on paper.

## Viva sentence starters
- "A substitution maps variables to terms."
- "Forward chaining is data-driven; backward chaining is goal-driven."
- "The proof tree shows which rules fired and which facts were used."
- "Internal child bindings are projected back to the parent condition to avoid
  variable leakage."
- "The system refuses to guess when it cannot prove the goal."
