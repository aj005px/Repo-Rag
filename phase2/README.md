# RepoRAG — Phase 2 (Offline Logic Mode)

Phase 2 is a separate, offline, rule-based assistant that lives entirely inside
this `phase2/` folder. It does **not** use an AI API, a local LLM, a text
generation model, embeddings, or any external AI service.

The one deliberate exception to "offline" is the optional **dynamic repository
import**. Importing a public GitHub repository runs `git clone`, which needs
internet once. Indexing a local folder or ZIP needs no network at all. After a
repository is indexed, every question about it is answered from the local
SQLite database, offline.

It answers only from a small, verified knowledge base plus repositories you
import, and it can explain which facts and rules produced an answer. When it
cannot prove something, it says so instead of guessing.

> Phase 1 (the FastAPI + React RAG assistant) is unchanged. Phase 2 does not
> import any Phase 1 module.

---

## Quick start

Phase 2 uses **only the Python standard library**. There is nothing to install.

```bash
# From the repository root
python -m phase2
```

Then open <http://127.0.0.1:8001>.

Options:

```bash
python -m phase2 --port 8011 --verbose
python -m phase2 --host 127.0.0.1 --port 8001
```

Run the tests (pytest is only needed for development):

```bash
backend/.venv/bin/python -m pytest phase2/tests -q
```

All Phase 2 tests run and pass, including the inference tests.

---

## What works now

- Offline HTTP server and browser UI (no build step).
- Intent recognition with regex + TF-IDF cosine similarity (standard library).
- Knowledge-base loader with validation and provenance checks.
- Direct fact answers (file counts, chunk counts, owners, languages, features,
  endpoints, limitations, providers, phase comparison, offline status).
- Conversation state, follow-up questions, `why`, `help`, `reset`.
- Full inference engine: `unify()`, `forward_chain()`, `backward_chain()`.
- 18 domain rules grounded in the 84 verified facts.
- YES/NO rule questions with substitutions, fired rules, facts used, proof
  trees, and `Why?` explanations.
- Threshold policies for "large" (>= 100 files) and "many chunks"
  (>= 100 chunks).
- Safe refusal for out-of-domain questions and for unmapped rule questions.
- **Dynamic repository import**: public GitHub HTTPS URLs via the Git CLI, plus
  local folders and ZIP archives for fully offline use.
- Local indexing of directory structure, file extensions/languages, README and
  useful source content, with symbol and dependency extraction.
- Repository-specific queries for structure, directory listings, file search,
  file explanations, function/class search, architecture summaries, and
  dependencies.
- Per-repository fact isolation: imported repositories never contaminate the
  frozen 84-fact snapshot or each other.

## Dynamic repository import

Imported repositories are indexed locally and queried entirely offline. The
import itself is the only network step, and only for a GitHub URL.

| Source | Input | Network |
|---|---|---|
| GitHub | `https://github.com/owner/repo` | Yes, once (`git clone`) |
| Local folder | Absolute or relative server-side path | No |
| Local ZIP | Absolute or relative server-side `.zip` path | No |

### Safety rules

- Only `https://github.com/<owner>/<repo>` URLs are accepted. `http://`, SSH,
  `git@`, other hosts, credentials, ports, query strings, and fragments are
  rejected before Git runs.
- Git is invoked with an argument list and `shell=False`; prompts are disabled
  with `GIT_TERMINAL_PROMPT=0`. Cloning is shallow (`--depth 1`, single branch,
  no tags).
- Local paths are resolved and validated; symlinked/relative traversal is
  contained. ZIP extraction rejects absolute paths and `..` traversal.
- File-count, per-file size, total size, and ZIP entry limits are enforced.
- `.git`, `node_modules`, virtualenvs, build output, caches, binaries, `.env`
  files, and secret-looking content are excluded from the index.
- Duplicate imports are rejected. Deleting a repository removes only that
  repository's rows.

### Stored data

Imported metadata is written to the existing `data/reporag.db` in new
`phase2_repositories`, `phase2_files`, `phase2_symbols`, and
`phase2_dependencies` tables. The Phase 1 schema and rows are untouched.

Each imported repository gets its own dynamic facts (source type, counts,
languages, README, entry point, dependencies) keyed by `<source>:<name>`:
`github:owner/repo`, `local:name`, or `zip:name`. Dynamic facts are isolated per
repository; they never mix with the frozen 84 facts.

---

## Implementation status

The inference functions and rules are implemented. See
[`docs/AI_ASSISTANCE_DECLARATION.md`](docs/AI_ASSISTANCE_DECLARATION.md) for the
AI-assistance record required by the assignment.

Viva help:

- [`docs/VIVA_PREPARATION.md`](docs/VIVA_PREPARATION.md) — architecture, actual algorithms, all 18 rules, real proof trees, 20 Q&A, tracing exercises.
- [`docs/QUICK_REVISION.md`](docs/QUICK_REVISION.md) — last-minute cheat sheet.
- [`docs/RULE_PLANNING.md`](docs/RULE_PLANNING.md) — the implemented rule set and its grounding.
- [`docs/AI_ASSISTANCE_DECLARATION.md`](docs/AI_ASSISTANCE_DECLARATION.md) — AI-use record and what the team must verify.
- [`docs/FINAL_REPORT.md`](docs/FINAL_REPORT.md) — modified files, test results, proof traces, and remaining limitations.

---

## Folder layout

```text
phase2/
├── __init__.py
├── __main__.py              # python -m phase2
├── app.py                   # stdlib HTTP server + JSON API
├── config.py                # one small settings module
├── knowledge/
│   ├── facts.json           # 84 verified facts, each with a source
│   ├── rules.json           # 18 IF-THEN domain rules
│   └── intents.json         # intent examples + regex patterns
├── engine/
│   ├── terms.py             # Atom, Fact, Rule, ProofNode, result types
│   ├── kb.py                # load + validate knowledge
│   ├── intent.py            # regex + TF-IDF cosine intent recognition
│   ├── inference.py         # unify / forward_chain / backward_chain
│   ├── dialogue.py          # sessions, follow-ups, rule goals, answers
│   ├── repository.py        # URL validation, import, index, store, queries
│   └── explain.py           # proof and fact explanations
├── ui/
│   ├── index.html
│   ├── style.css
│   └── app.js
├── tests/
│   ├── conftest.py
│   ├── test_kb.py
│   ├── test_intent.py
│   ├── test_dialogue.py
│   ├── test_unification.py
│   ├── test_forward_chain.py
│   ├── test_backward_chain.py
│   ├── test_inference_integration.py
│   ├── test_repository.py
│   ├── test_app_repository.py
│   └── test_offline.py
└── docs/
    ├── design.md
    ├── student_tasks.md
    ├── proof_trees_TEMPLATE.md
    ├── comparison_TEMPLATE.md
    ├── RULE_PLANNING.md
    ├── VIVA_PREPARATION.md
    ├── QUICK_REVISION.md
    ├── AI_ASSISTANCE_DECLARATION.md
    └── FINAL_REPORT.md
```

---

## Knowledge base

### Facts (`knowledge/facts.json`)

Every fact has an `id`, an `atom`, a `source`, and human-readable `text`:

```json
{
  "id": "F044",
  "atom": ["repo_file_count", "aj005px/Movie-Recommender", 3],
  "source": "data/reporag.db snapshot (repositories and files tables)",
  "text": "aj005px/Movie-Recommender has 3 indexed files."
}
```

The repository counts are a **frozen snapshot** of the Phase 1 SQLite index,
taken on **2026-12-09**. They are not live GitHub data. If you re-index a
repository, update these facts by hand and change the snapshot date.

### Rules (`knowledge/rules.json`)

The file contains **18 domain rules**. Every rule has an `id`, a `head`
(conclusion), a `body` (conditions), and a human-readable `explanation`:

```json
{
  "id": "R06",
  "head": ["llm_powered", "?app"],
  "body": [["provider_supported", "?app", "?provider"]],
  "explanation": "If an application supports any LLM provider, then the application is LLM-powered."
}
```

The rules cover:

- technology, capabilities, and providers (R01–R07);
- offline/indexing phase properties (R08–R09);
- public-repo, reindexing, authentication, and API properties (R10–R13);
- repositories: indexed, ownership, languages, Python, documentation (R14–R18).

The loader rejects malformed rules, duplicate IDs, facts without a source, and
unsafe head variables (a head variable that never appears in the body).

See [`docs/RULE_PLANNING.md`](docs/RULE_PLANNING.md) for the full table and
grounding facts.

---

## API

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/` | Phase 2 browser UI |
| `GET` | `/api/phase2/health` | Status, engine readiness, knowledge summary |
| `GET` | `/api/phase2/kb/summary` | Counts and predicates |
| `GET` | `/api/phase2/kb/facts` | All facts |
| `GET` | `/api/phase2/kb/rules` | All rules |
| `POST` | `/api/phase2/chat` | `{ "message": "...", "session_id": "..." }` |
| `POST` | `/api/phase2/reset` | `{ "session_id": "..." }` |
| `GET` | `/api/phase2/repositories` | List imported repositories |
| `GET` | `/api/phase2/repositories/detail?repo_id=...` | Files and dependencies for one import |
| `POST` | `/api/phase2/repositories/import` | `{ "source_type": "url\|folder\|zip", "source": "..." }`; returns a job |
| `GET` | `/api/phase2/imports` | List recent import jobs |
| `GET` | `/api/phase2/imports/{job_id}` | Poll one import job's progress |
| `DELETE` | `/api/phase2/repositories?repo_id=...` | Delete one imported repository |

Chat response fields:

```text
status          answered | follow_up | missing | unsupported | rule_pending
intent          recognised intent name
intent_method   regex | tfidf | fallback
answer          human-readable answer
facts_used      facts that support the answer
sources         provenance of those facts
follow_up       the next question, when information is missing
rules_fired     rule IDs used by a proof
proof           proof tree (nested atom / rule_id / substitution nodes)
proof_text      full readable proof used by "why"
goal            the goal atom sent to backward_chain
bindings        variable substitutions for that goal
engine          which inference functions are ready
can_explain     true when a fact/proof explanation exists
duration_ms     server-side response time
```

---

## Answer policy (no invented answers)

| Status | Meaning |
|---|---|
| `answered` | A verified fact or a proved rule answers the question |
| `follow_up` | Information is missing; the assistant asks for it |
| `missing` | The question is understood but the fact is absent |
| `unsupported` | The question is outside the domain or the rule goal is unmapped |
| `rule_pending` | Legacy state retained for compatibility; mapped rule questions use `answered` |

For KB-complete predicates (for example "is this repository indexed"), "not
proved" is reported as NO. The answer text states that no proof was found. The
assistant never fabricates a fact or a proof.

---

## Design choices for a low-resource PC

- Standard library only at runtime: no `sentence-transformers`, no Torch, no
  model downloads, no pip install.
- TF-IDF index over a few dozen intent examples starts in milliseconds.
- One small threaded HTTP server on port `8001`; Phase 1 stays on `8000`.
- Request bodies are capped at 64 KB.
- The UI is plain HTML/CSS/JS, so there is no build step and no `node_modules`
  cost for Phase 2.

---

## Offline verification

The test suite includes `test_offline.py`, which statically rejects forbidden
imports (LLM/AI clients) and network-client calls in Phase 2 application code.
The repository importer uses the external `git` executable through
`subprocess`, not an HTTP client, so it stays outside those forbidden imports.

You can confirm offline querying by importing a **local folder or ZIP**, then
disconnecting the network and running `python -m phase2`: every structure, file,
symbol, architecture, and dependency question still works. A GitHub URL import
is the only action that requires internet, and only while the clone runs.

---

## Academic integrity

AI assistance was used to implement Phase 2 under the updated faculty guidance.
The exact scope and the items the team must verify are recorded in
[`docs/AI_ASSISTANCE_DECLARATION.md`](docs/AI_ASSISTANCE_DECLARATION.md). The
team must be able to explain the algorithms, rules, substitutions, and proof
trees, and should attach any written faculty clarification to the report.
