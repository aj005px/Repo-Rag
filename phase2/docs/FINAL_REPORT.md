# Phase 2 — Final Implementation Report

**Project:** RepoRAG GitHub Assistant — Phase 2 (Offline Logic Mode)
**Date:** 2026-12-10
**Runtime:** Python standard library only (offline querying, no LLM, no external AI API, no chatbot framework)
**Engine status:** `ENGINE_READY = True`; all three inference functions report `implemented`.

---

## 1. Objective and result

Phase 2 rebuilds the GitHub assistant as an offline rule-based system. It answers
only from a frozen knowledge base of **84 verified facts** and **18 IF-THEN
rules**, proves YES/NO questions with the inference engine, shows the proof, and
refuses to guess when it cannot prove an answer.

On top of that snapshot, Phase 2 can **import additional repositories** and
index them locally: a public GitHub HTTPS URL via the Git CLI, or a local folder
or ZIP. GitHub import needs internet once for `git clone`; local imports and all
subsequent questions are fully offline. Imported data lives in new `phase2_*`
tables in the existing `data/reporag.db`, and each repository's facts stay
isolated from the frozen snapshot and from every other import.

Phase 1 was preserved unchanged. Phase 2 runs independently on port `8001`;
Phase 1 remains on port `8000`.

### Implemented

- `unify()` — full unification with symmetric binding, chained substitution
  resolution, arity/predicate checks, and no mutation of the caller's
  substitution.
- `forward_chain()` — fixed-point data-driven inference with duplicate
  suppression, unsafe-conclusion rejection, and safety limits.
- `backward_chain()` — goal-driven proof search with direct-fact leaves, rule
  recursion, cycle/depth guards, substitutions, and proof trees.
- **18 domain rules** (`R01`–`R18`) grounded in the existing facts, including
  multi-step dependencies (`R04`–`R07` → `R03`, `R10` → `R02`, `R17`/`R18` →
  `R16`).
- Dialogue integration: YES/NO rule answers, missing-repository follow-ups,
  threshold answers, unsupported-question refusal, and `Why?` proof playback.
- **Dynamic repository import and indexing**: GitHub URL (Git CLI), local
  folder, and ZIP. Safe URL/path validation, subprocess argument lists,
  exclusions, size/entry limits, and duplicate handling.
- Repository-specific queries: structure, directory listing, file search, file
  explanation, symbol search, architecture summary, and dependency listing.
- Import UI in the browser: URL/folder/ZIP forms, progress polling, imported
  repository list, and delete.
- 149 Phase 2 tests and all Phase 1 tests passing.
- Viva, quick-revision, rule-planning, AI-assistance, and design documentation.

---

## 2. Files changed or created

No git repository is present in the workspace, so this list is based on the
working-tree changes made for Phase 2.

### Engine

| File | Change |
|---|---|
| `phase2/engine/inference.py` | Implemented `unify()`, `forward_chain()`, `_match_body()`, `backward_chain()`, substitution helpers, proof collectors, and `engine_status()`. Added the AI-assistance declaration docstring. Set `ENGINE_READY = True`. Fixed sibling-binding leakage in backward chaining. |
| `phase2/engine/dialogue.py` | Rewrote the dialogue layer to import `backward_chain` and `explain_result`; added `RuleRequest`, deterministic text-to-goal mapping, missing-repository follow-ups, YES/NO answers, threshold policies, proof payload fields, and `Why?` proof playback. Extended it with optional `RepositoryManager` support, dynamic intents, per-repository knowledge bases, and file/structure slot extraction. |
| `phase2/engine/terms.py` | Updated the module docstring to point to the implemented inference module. |
| `phase2/engine/explain.py` | Updated the `explain_result()` docstring to reference `backward_chain`. |
| `phase2/engine/repository.py` | **New.** GitHub URL validation, safe folder/ZIP import, indexer with exclusions, SQLite store (`phase2_*` tables), dynamic facts, evidence-based query handlers, and a background import-job manager. |
| `phase2/config.py` | Added the Phase 2 database path, import work directory, and import limits (files, sizes, ZIP entries, clone timeout). |

### Knowledge

| File | Change |
|---|---|
| `phase2/knowledge/rules.json` | Authored the 18 domain rules `R01`–`R18`. |
| `phase2/knowledge/facts.json` | Frozen 84-fact snapshot with provenance; used by all rules and answers. |
| `phase2/knowledge/intents.json` | Added dynamic repository intents: architecture, structure, directory listing, file search, file explanation, symbol search, and dependencies. |

### App and UI

| File | Change |
|---|---|
| `phase2/app.py` | Wired a `RepositoryManager` and `ImportJobManager` into `AppState`; added list/detail/import/status/delete endpoints and CORS `DELETE`. |
| `phase2/ui/index.html` | Added GitHub/folder/ZIP import forms, progress/status area, imported-repository list, and updated copy. |
| `phase2/ui/app.js` | Added import submission and progress polling, repository rendering/deletion, and imported counts while keeping the original chat behaviour. |
| `phase2/ui/style.css` | Added styles for import forms, progress bar, import status, and repository cards. |

### Tests

| File | Change |
|---|---|
| `phase2/tests/test_dialogue.py` | Replaced the stub-era `rule_pending` test with YES, NO, missing-repository follow-up, proof/`Why?`, recursive-proof, and safe-refusal tests. |
| `phase2/tests/test_inference_integration.py` | **New.** Integration tests for rule count, forward-chaining coverage, multi-fact proofs, recursive proofs, negative goals, and proof-tree substitutions. |
| `phase2/tests/test_repository.py` | **New.** URL validation, folder/ZIP import, exclusions, limits, secret withholding, persistence, multiple-repository isolation, dynamic proofs, query handlers, dialogue integration, and background jobs. |
| `phase2/tests/test_app_repository.py` | **New.** HTTP endpoint tests using stdlib `http.client` against an ephemeral local server and temporary database. |
| `phase2/tests/test_unification.py` | Updated the module docstring to describe the implemented unit tests. |
| `phase2/tests/test_forward_chain.py` | Updated the module docstring to describe the implemented unit tests. |
| `phase2/tests/test_backward_chain.py` | Updated the module docstring to describe the implemented unit tests. |

### Documentation

| File | Change |
|---|---|
| `phase2/README.md` | Removed stub/student-task wording; documented the implemented engine, 18 rules, proof payload, answer states, and AI-assistance policy. |
| `phase2/docs/VIVA_PREPARATION.md` | **New/rewritten.** Architecture, actual algorithms, the binding-propagation bug and fix, all 18 rules, real proof trees, 20 Q&A, tracing exercises, Phase 1 vs Phase 2, and an 8–10 minute demo. |
| `phase2/docs/QUICK_REVISION.md` | **New/rewritten.** Concise cheat sheet with algorithms, proof shapes, rules, statuses, thresholds, numbers, and demo order. |
| `phase2/docs/AI_ASSISTANCE_DECLARATION.md` | **New.** Accurate record of AI assistance under the updated faculty guidance, plus what the team must personally verify. |
| `phase2/docs/RULE_PLANNING.md` | **Rewritten.** Implemented predicate inventory, all 18 rules with grounding facts, dependencies, positive/negative queries, and threshold policies. |
| `phase2/docs/student_tasks.md` | **Rewritten.** Now records the implemented engine, rules, dialogue integration, test results, and remaining report items. |
| `phase2/docs/design.md` | Removed "STUDENT" wording; documented the implemented inference contracts, dialogue integration, and answer semantics. |
| `phase2/docs/FINAL_REPORT.md` | **New.** This report. |
| `README.md` (root) | Added a Phase 1 vs Phase 2 overview and the Phase 2 import workflow, with the internet-only-for-GitHub-clone clarification. |

---

## 3. Inference algorithms

### `unify(pattern, fact, subst=None)`

Returns a new substitution dictionary that makes the two atoms equal, or `None`.

1. Copy the incoming substitution so the caller's dictionary is not modified.
2. Reject different predicates or different argument counts.
3. Compare arguments left to right.
4. Resolve variables that are already bound, following chains such as
   `?a → ?b → "x"`.
5. Bind an unbound variable on either side (symmetric).
6. Reject two different constants.
7. Return the new substitution on success.

### `forward_chain(facts, rules, max_iterations=100, max_facts=10000)`

Data-driven inference:

1. Start with all facts in a working set.
2. For each rule, recursively match the whole body against known facts.
3. Apply each satisfying substitution to the rule head.
4. Skip conclusions that still contain variables or already exist.
5. Add new facts and repeat until a full pass adds nothing (fixed point).
6. Stop early at `max_iterations` or `max_facts`.

On the real knowledge base: **2 iterations, 56 derived facts, all 18 rules
fired**.

### `backward_chain(goal, facts, rules, subst=None, max_depth=100, visited=None)`

Goal-driven inference:

1. Apply the current substitution to the goal.
2. Reject cycles using `visited` and reject runaway recursion with `max_depth`.
3. Try direct fact matches first; return a `proved` result with a fact leaf.
4. Otherwise try every rule whose head unifies with the goal.
5. Recursively prove each body condition with the accumulated substitution.
6. Build a `ProofNode` containing the atom, rule ID, children, substitution, and
   explanation.
7. Return `missing` when conditions were attempted but unavailable, else
   `unknown`. Never invent a proof.

### Binding-propagation fix

While proving sibling body conditions, only bindings for variables that occur in
the current condition are propagated. Internal variables from a child rule (for
example `?provider` inside `R03`) must not leak into the next sibling. Without
this projection, `R07` could prove `Ollama` but then incorrectly reuse
`?provider = Ollama` for the `Gemini` condition. This was found by the dialogue
proof test and fixed in `backward_chain()`.

---

## 4. The 18 rules

| ID | Conclusion | Body | Grounding |
|---|---|---|---|
| R01 | `technology_used(?app, ?tech)` | `uses_technology(?app, ?tech)` | F003–F012 |
| R02 | `capability(?app, ?feature)` | `has_feature(?app, ?feature)` | F015–F020 |
| R03 | `provider_supported(?app, ?provider)` | `uses_provider(?app, ?provider)` | F013–F014 |
| R04 | `local_llm_supported(?app)` | `provider_supported(?app, "Ollama")` | F013 via R03 |
| R05 | `cloud_llm_supported(?app)` | `provider_supported(?app, "Gemini")` | F014 via R03 |
| R06 | `llm_powered(?app)` | `provider_supported(?app, ?provider)` | F013/F014 via R03 |
| R07 | `multi_provider_support(?app)` | both Ollama and Gemini providers | F013+F014 via R03 |
| R08 | `offline_capable("Phase 2")` | `works_offline("Phase 2","yes")` | F028 |
| R09 | `indexing_requires_internet("Phase 1")` | `requires_internet_for_indexing("Phase 1","yes")` | F029 |
| R10 | `public_repo_assistant(?app)` | `capability(...)` + public-only `limitation(...)` | F015 via R02, F021 |
| R11 | `manual_reindex_required(?app)` | no-real-time-update `limitation(...)` | F023 |
| R12 | `auth_not_supported(?app)` | no-authentication `limitation(...)` | F022 |
| R13 | `api_available(?app)` | `exposes_endpoint(?app,?method,?path)` | F030–F039 |
| R14 | `repo_is_indexed(?repo)` | `indexed_repository(?repo)` | F040, F050, F058, F066 |
| R15 | `repo_owned_by(?repo,?owner)` | `repo_owner(?repo,?owner)` | F041, F051, F059, F067 |
| R16 | `repo_supports_language(?repo,?lang)` | `repo_language_count(?repo,?lang,?count)` | F047–F049, F057, F065, F072–F080 |
| R17 | `repo_is_python(?repo)` | `repo_supports_language(?repo,"python")` | via R16 |
| R18 | `repo_is_documented(?repo)` | `repo_supports_language(?repo,"markdown")` | via R16 |

The rule language has no arithmetic. Therefore `"large"` and `"many chunks"` are
dialogue policies (`>= 100` files/chunks), and the supporting fact is shown in
the answer and `Why?` text.

---

## 5. Dynamic repository import

### Flow

1. The UI or API calls `POST /api/phase2/repositories/import` with a
   `source_type` of `url`, `folder`, or `zip`.
2. Obvious validation errors (bad URL, missing path, bad ZIP) are rejected
   synchronously with HTTP `400`; duplicates return `409`.
3. A background job clones (for GitHub) or copies/extracts (for local), then
   walks the tree, applies exclusions, reads useful text, extracts symbols and
   dependency manifests, and writes rows to SQLite.
4. The UI polls `GET /api/phase2/imports/{job_id}` for progress and then
   refreshes the imported-repository list.

### GitHub safety

- Only `https://github.com/<owner>/<repo>` is accepted. `http://`, SSH,
  `git@`, other hosts, credentials, ports, query strings, and fragments are
  rejected before Git runs.
- `git clone` uses `subprocess.run([...], shell=False)` with
  `GIT_TERMINAL_PROMPT=0`, `GIT_LFS_SKIP_SMUDGE=1`, `--depth 1`,
  `--single-branch`, and `--no-tags`. Repository input is never interpolated
  into a shell string.
- Clone failures are reported as import errors; the temporary folder is removed.

### Local and ZIP safety

- Folder imports are read-only and do not modify the source.
- ZIP extraction rejects absolute paths and `..` traversal, caps entry count,
  and removes the temporary extraction folder afterwards.
- File-count, per-file size, and total-size limits are enforced.

### Exclusions

Skipped: `.git`, `node_modules`, virtualenvs (`venv`, `.venv`, `env`), build
output (`dist`, `build`, `target`), caches (`__pycache__`, `.pytest_cache`,
`.mypy_cache`), common binary/media extensions, `.env` files, and files whose
content looks like a credential. Such files may still be listed with
`is_secret` set, but their content is withheld from answers.

### Storage

New tables in the existing `data/reporag.db`:

- `phase2_repositories` — identity and summary metadata;
- `phase2_files` — path, language, size, line count, optional content;
- `phase2_symbols` — classes/functions/methods with file and line;
- `phase2_dependencies` — ecosystem, name, version spec, source file.

Phase 1 tables and rows are not changed.

### Per-repository facts

Each import gets a dynamic knowledge base keyed by `github:owner/repo`,
`local:name`, or `zip:name`. Facts include `indexed_repository`, `repo_owner`,
`repo_description`, `repo_source_type`, `repo_source`, `repo_imported_at`,
`repo_file_count`, `repo_chunk_count`, `repo_symbol_count`,
`repo_language_count`, `repo_has_readme`, `repo_entry_point`, and
`repo_dependency`. The same 18 rules are reused; because facts are separated by
repository identity, no proof can mix two repositories or the frozen snapshot.

### Query handlers

| Question | Handler |
|---|---|
| structure/tree/layout | `structure()` |
| list a directory | `list_directory()` |
| find files by name/glob | `find_files()` |
| explain a file | `explain_file()` |
| find functions/classes/symbols | `find_symbols()` |
| summarize architecture | `architecture()` |
| list dependencies | `dependencies()` |

Each handler returns `answered` with evidence or `missing` with an explicit "I
will not guess" message. Detailed questions about a frozen-snapshot repository
tell the user to import it first, because the snapshot stores counts but not
file contents.

---

## 6. Example proof traces

### YES — LLM powered

Question: `is RepoRAG llm powered`
Goal: `llm_powered('RepoRAG')`

```text
llm_powered('RepoRAG')                      [rule R06, {?app: RepoRAG}]
└── provider_supported('RepoRAG','Ollama')  [rule R03, {?app: RepoRAG, ?provider: Ollama}]
    └── uses_provider('RepoRAG','Ollama')   [fact F013]
```

### YES — multiple providers (two sibling conditions)

Question: `does RepoRAG support multiple providers`
Goal: `multi_provider_support('RepoRAG')`

```text
multi_provider_support('RepoRAG')                 [rule R07, {?app: RepoRAG}]
├── provider_supported('RepoRAG','Ollama')        [rule R03]
│   └── uses_provider('RepoRAG','Ollama')         [fact F013]
└── provider_supported('RepoRAG','Gemini')        [rule R03]
    └── uses_provider('RepoRAG','Gemini')         [fact F014]
```

### YES — recursive repository language proof

Question: `is Movie-Recommender written in python`
Goal: `repo_is_python('aj005px/Movie-Recommender')`

```text
repo_is_python('aj005px/Movie-Recommender')             [rule R17]
└── repo_supports_language('...','python')              [rule R16]
    └── repo_language_count('...','python',1)           [fact F048]
```

### NO — threshold policy

Question: `is raccoon-os large`

```text
Fact: repo_file_count('aj005px/raccoon-os', 1)
Policy: indexed files >= 100 means "large"
1 < 100 → NO
```

### NO — language not present

Question: `is raccoon-os written in python`

Backward chaining tries `R17 → R16 → repo_language_count(raccoon-os, python, ?n)`
and finds no matching fact (raccoon-os facts are markdown), so the goal is not
proved and the answer is NO.

---

## 7. Test results

All commands were run from the repository root unless noted.

### Inference suites

```bash
PYTHONDONTWRITEBYTECODE=1 backend/.venv/bin/python -m pytest \
  -p no:cacheprovider \
  phase2/tests/test_unification.py \
  phase2/tests/test_forward_chain.py \
  phase2/tests/test_backward_chain.py -q
```

Result: **17 passed**.

### Full Phase 2 suite

```bash
PYTHONDONTWRITEBYTECODE=1 backend/.venv/bin/python -m pytest \
  -p no:cacheprovider phase2/tests -q
```

Result: **149 passed** (includes the new repository import and HTTP endpoint tests).

### Dynamic repository suites

```bash
PYTHONDONTWRITEBYTECODE=1 backend/.venv/bin/python -m pytest \
  -p no:cacheprovider \
  phase2/tests/test_repository.py \
  phase2/tests/test_app_repository.py -q
```

Result: **54 passed**. These tests use local folders, temporary ZIP archives,
and an ephemeral HTTP server, so they never need the network. They cover URL
validation, exclusions, limits, secret withholding, persistence, multiple-repo
isolation, dynamic rule proofs, all query handlers, dialogue integration,
background jobs, and the HTTP endpoints.

A manual GitHub clone smoke test was also run against
`https://github.com/octocat/Hello-World` (1 Markdown file indexed, temporary
clone folder removed). This is the only test that needs internet.

### Phase 1 regression suite

```bash
cd backend
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest \
  -p no:cacheprovider app/tests/test_github.py -q
```

Result: **3 passed, 1 warning** (pre-existing settings warning).

### JSON validation

```bash
python3 -m json.tool phase2/knowledge/facts.json >/dev/null
python3 -m json.tool phase2/knowledge/rules.json >/dev/null
```

Result: **valid**.

### Live HTTP smoke test

Started with `python -m phase2 --port 8017` and exercised the real JSON API:

| Flow | Result |
|---|---|
| `GET /api/phase2/health` | `ok`; engine ready; 84 facts; 18 rules |
| `is RepoRAG llm powered` | `answered` — YES |
| `does RepoRAG support multiple providers` | `answered` — YES |
| `does RepoRAG support authentication` | `answered` — NO (negative capability proved) |
| `is raccoon-os large` | `answered` — NO (1 file < 100) |
| `is this repository eligible by the rules` | `unsupported` — safe refusal |
| `is it indexed` then `raccoon-os` | `follow_up` then `answered` — YES |
| `why` after the multi-provider proof | `explained` — proof tree with R07 |
| `GET /api/phase2/repositories` (before import) | `count: 0` |
| `POST /api/phase2/repositories/import` with a temp folder | `202`; job succeeds; 4 files indexed |
| `GET /api/phase2/imports/{job_id}` | progress reaches `100`, status `succeeded` |
| `show the structure of <imported>` | `answered` — file tree |
| `explain file src/app.py in <imported>` | `answered` — symbols and purpose evidence |
| duplicate import of the same folder | `409` — duplicate rejected |
| `DELETE /api/phase2/repositories?repo_id=...` | `200`; repository removed |

All flows behaved as designed.

---

## 8. How to run

```bash
# From the repository root
python -m phase2                 # http://127.0.0.1:8001
python -m phase2 --port 8017 --verbose
```

No installation is required at runtime. `pytest` is only needed to run the test
suites.

---

## 9. Remaining limitations

1. **Frozen snapshot plus imports.** The 84 static facts are a snapshot of
   `data/reporag.db` dated 2026-12-09, and they are not updated automatically.
   Imported repositories are indexed when you add them; re-import after a
   repository changes. Local imports and all querying are offline, but a GitHub
   import needs internet while `git clone` runs.
2. **No arithmetic in rules.** Numeric policies such as `"large"` (>= 100 files)
   and `"many chunks"` (>= 100 chunks) live in `dialogue.py`, not in
   `rules.json`. The supporting fact is still shown, but the threshold is not a
   first-class rule predicate.
3. **Finite question mapping.** Rule questions are mapped by deterministic cue
   phrases in `_parse_rule_question()`. A paraphrase outside those cues returns
   the safe `unsupported` answer rather than guessing. Extending coverage means
   adding a mapping and a test.
4. **Closed-world answer only for KB-complete predicates.** For example,
   `repo_is_indexed` reports NO when the fact is absent. General negation is not
   implemented; the engine returns `missing`/`unknown` and says so.
5. **Linear search.** Backward chaining scans facts and rules per goal and
   forward chaining rescans known facts each pass. This is fast for 84 facts and
   18 rules but would need indexing for a much larger knowledge base.
6. **No authentication or persistence.** The dialogue stores sessions in memory;
   restarting the process clears them. This matches the offline demo scope.
7. **Phase 1 comparison table not populated with live Phase 1 outputs.**
   `docs/comparison_TEMPLATE.md` remains a template; running a 10-query side-by-
   side comparison against the live Phase 1 backend is still a report task.
8. **Proof-tree and CNF templates.** `docs/proof_trees_TEMPLATE.md` remains a
   template. Real examples are provided in this report and in
   `docs/VIVA_PREPARATION.md`, but the template itself is not a submission-ready
   proof document.
9. **AI-assistance declaration requires team review.** The declaration records
   the AI tool and scope accurately. The team must read and verify the code,
   re-run the tests, sign/adapt the declaration, and attach any written faculty
   clarification.
10. **No semantic intent model.** Intent recognition uses regex plus TF-IDF
    cosine similarity over curated examples. It is offline and lightweight but
    less flexible than an embeddings model.
11. **Repository import is bounded and heuristic.** Limits cap file count,
    file size, total size, ZIP entries, and clone time. Secret detection is
    pattern-based (file names and simple content rules), not a full secret
    scanner, and symbol/dependency extraction is language-heuristic rather than
    a complete parser.
12. **Import paths are server-side.** The folder/ZIP forms accept paths on the
    machine running the Phase 2 server; they are not browser uploads.

---

## 10. Verification checklist for the team

- [ ] Read `phase2/engine/inference.py` line by line and explain all three
      functions.
- [ ] Trace one `unify()` call and one proof on paper.
- [ ] Confirm all 18 rules against `phase2/knowledge/facts.json`.
- [ ] Re-run the test commands in section 7 and confirm 17 / 149 / 3 pass,
      plus the dynamic-repository suites.
- [ ] Demo the live flows in section 7, including a `why` proof and a local
      folder import followed by a structure/file question.
- [ ] Confirm Phase 1 is untouched and still runs on port 8000.
- [ ] Review and sign `docs/AI_ASSISTANCE_DECLARATION.md`.
- [ ] Attach any written faculty clarification about AI assistance.
- [ ] Replace the remaining report templates if the submission requires them.
