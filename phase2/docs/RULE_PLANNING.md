# Phase 2 — Implemented Rule Set

This file records the **18 rules that are implemented** in
`phase2/knowledge/rules.json`. Every rule is grounded in the 84 verified facts
and every head variable also appears in the body (safety check in `kb.py`).

## Predicate inventory (source facts)

| Predicate | Facts | Meaning |
|---|---:|---|
| `repo_language_count` | 14 | repo, language, file count |
| `uses_technology` | 10 | app, technology |
| `exposes_endpoint` | 10 | app, HTTP method, path |
| `has_feature` | 6 | app, feature text |
| `limitation` | 5 | app, limitation text |
| `indexed_repository` | 4 | repo full name |
| `repo_owner` | 4 | repo, owner |
| `repo_default_branch` | 4 | repo, branch |
| `repo_file_count` | 4 | repo, count |
| `repo_chunk_count` | 4 | repo, count |
| `repo_indexed_at` | 4 | repo, timestamp |
| `repo_description` | 3 | repo, text |
| `uses_provider` | 2 | app, provider |
| `phase` | 2 | phase, description |
| `app_name`, `app_type`, `works_offline`, `requires_internet_for_indexing` | 1 each | app/phase properties |
| `repo_count`, `total_file_count`, `total_chunk_count`, `snapshot_date` | 1 each | index totals |

## Implemented rules

| ID | Head (conclusion) | Body (conditions) | Grounding |
|---|---|---|---|
| R01 | `technology_used(?app, ?tech)` | `uses_technology(?app, ?tech)` | F003–F012 |
| R02 | `capability(?app, ?feature)` | `has_feature(?app, ?feature)` | F015–F020 |
| R03 | `provider_supported(?app, ?provider)` | `uses_provider(?app, ?provider)` | F013–F014 |
| R04 | `local_llm_supported(?app)` | `provider_supported(?app, "Ollama")` | F013 via R03 |
| R05 | `cloud_llm_supported(?app)` | `provider_supported(?app, "Gemini")` | F014 via R03 |
| R06 | `llm_powered(?app)` | `provider_supported(?app, ?provider)` | F013/F014 via R03 |
| R07 | `multi_provider_support(?app)` | `provider_supported(?app,"Ollama")`, `provider_supported(?app,"Gemini")` | F013+F014 via R03 |
| R08 | `offline_capable("Phase 2")` | `works_offline("Phase 2","yes")` | F028 |
| R09 | `indexing_requires_internet("Phase 1")` | `requires_internet_for_indexing("Phase 1","yes")` | F029 |
| R10 | `public_repo_assistant(?app)` | `capability(?app,"Index public GitHub repositories")`, `limitation(?app,"Public GitHub repositories only")` | F015 via R02, F021 |
| R11 | `manual_reindex_required(?app)` | `limitation(?app,"No real-time repository updates; reindex manually")` | F023 |
| R12 | `auth_not_supported(?app)` | `limitation(?app,"No authentication or authorization")` | F022 |
| R13 | `api_available(?app)` | `exposes_endpoint(?app,?method,?path)` | F030–F039 |
| R14 | `repo_is_indexed(?repo)` | `indexed_repository(?repo)` | F040, F050, F058, F066 |
| R15 | `repo_owned_by(?repo,?owner)` | `repo_owner(?repo,?owner)` | F041, F051, F059, F067 |
| R16 | `repo_supports_language(?repo,?lang)` | `repo_language_count(?repo,?lang,?count)` | F047–F049, F057, F065, F072–F080 |
| R17 | `repo_is_python(?repo)` | `repo_supports_language(?repo,"python")` | via R16 |
| R18 | `repo_is_documented(?repo)` | `repo_supports_language(?repo,"markdown")` | via R16 |

## Multi-step dependencies

- R04, R05, R06 and R07 depend on R03 (`provider_supported`).
- R10 depends on R02 (`capability`).
- R17 and R18 depend on R16 (`repo_supports_language`).

These dependencies are why the proof trees are non-trivial and why forward
chaining needs a fixed-point loop.

## Positive and negative test queries

| Rule | Positive query | Negative / contrasting query |
|---|---|---|
| R04 | is RepoRAG locally powered | — |
| R06 | is RepoRAG llm powered | — |
| R07 | does RepoRAG support multiple providers | — |
| R08 | is phase 2 offline capable | — |
| R09 | does phase 1 need internet for indexing | — |
| R10 | is RepoRAG a public repo assistant | — |
| R11 | does RepoRAG require manual reindexing | — |
| R12 | does RepoRAG support authentication (answer flips to NO) | — |
| R13 | does RepoRAG have an API | — |
| R14 | is raccoon-os indexed | unknown repository (asks follow-up) |
| R15 | is raccoon-os owned by aj005px | wrong owner → NO |
| R16 | is Movie-Recommender written in python | is raccoon-os written in python → NO |
| R17 | is Movie-Recommender written in python | is raccoon-os written in python → NO |
| R18 | is raccoon-os documented | — |

Threshold policies (implemented in `dialogue.py`, not in rule JSON because the
rule language has no arithmetic):

- "large" = `repo_file_count >= 100`.
- "many chunks" = `repo_chunk_count >= 100`.
- Both show the supporting fact in `Why?`.

## Verification

```bash
backend/.venv/bin/python -m pytest phase2/tests/test_inference_integration.py -q
```

The integration tests check that:

- there are at least 15 rules;
- every rule fires in forward chaining;
- recursive proofs use R17 → R16;
- negative goals are not proved;
- proof trees contain substitutions and fact leaves.
