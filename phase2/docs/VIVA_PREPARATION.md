# Phase 2 — Viva Preparation Guide

This guide describes the **implemented** Phase 2 system in `phase2/`. It covers
the architecture, every important file, the three inference algorithms, all 18
rules, real substitutions and proof trees, likely viva questions, tracing
exercises, and a short faculty demonstration.

> AI-assistance note: per the updated faculty guidance, AI assistance was used
> to implement the inference functions and the domain rules. See
> `docs/AI_ASSISTANCE_DECLARATION.md`. You should still be able to explain and
> defend every line below.

---

## 1. Project architecture

```text
Browser (phase2/ui)
   │  POST /api/phase2/chat {message, session_id}
   v
app.py  (stdlib ThreadingHTTPServer, port 8001)
   │
   ├── engine/repository.py  (RepositoryManager + ImportJobManager)
   │        ├── GitHub URL validation + git clone (the only network step)
   │        ├── local folder / ZIP import (offline)
   │        ├── indexer + SQLite store (data/reporag.db, phase2_* tables)
   │        └── structure/file/symbol/dependency query handlers
   │
   v
engine/dialogue.py  (DialogueManager)
   │
   ├── engine/intent.py    regex → TF-IDF cosine → fallback
   ├── engine/kb.py        load/validate facts + rules, direct lookups
   │
   └── engine/inference.py
           ├── unify()           match a pattern against a fact
           ├── forward_chain()   derive all consequences (data-driven)
           └── backward_chain()  prove one goal and build a proof tree
   │
   v
engine/explain.py  formats facts and proof trees for the UI and "Why?"
```

Knowledge is data, not code:

- `knowledge/facts.json` — 84 verified facts, each with `id`, `atom`, `source`, `text`.
- `knowledge/rules.json` — 18 IF-THEN rules.
- `knowledge/intents.json` — example questions and regex patterns.

The frozen knowledge base is fully offline. Imported repositories are stored in
the existing `data/reporag.db` under separate `phase2_*` tables. Importing a
GitHub URL runs `git clone`, which needs internet once; local folder/ZIP imports
and all later querying are offline. There are no API keys or model downloads.

## 2. Important files

| File | Purpose | Viva relevance |
|---|---|---|
| `app.py` | Serves the UI and JSON API with `http.server` | Shows the app is offline and dependency-free |
| `config.py` | Host, port, paths, intent threshold | Explains tuning and low-resource choices |
| `engine/terms.py` | `Atom`, `Fact`, `Rule`, `ProofNode`, result types | Defines the logic vocabulary |
| `engine/kb.py` | Loads JSON, validates, indexes facts by predicate | Separates knowledge from code |
| `engine/intent.py` | Regex + TF-IDF + cosine + fallback | Intent recognition without heavy ML |
| `engine/inference.py` | `unify`, `forward_chain`, `backward_chain` | Core of the assignment |
| `engine/dialogue.py` | Sessions, follow-ups, rule-goal mapping, `Why?` | Context and safe answer policy |
| `engine/repository.py` | Safe import, indexing, SQLite store, repository queries | Dynamic repo import and fact isolation |
| `engine/explain.py` | Formats facts and proof trees | Explains answers |
| `tests/` | Unit, integration, offline guard tests | Proves correctness and safety |

## 3. `unify()` — actual implementation

**Purpose:** match a possibly-variable pattern atom against another atom and
return the variable bindings, or `None` if they cannot match.

Inputs and outputs from the project:

```python
unify(
    Atom("repo_owner", ("?repo", "?owner")),
    Atom("repo_owner", ("aj005px/raccoon-os", "aj005px")),
    {},
)
# -> {"?repo": "aj005px/raccoon-os", "?owner": "aj005px"}
```

Step by step (`engine/inference.py`):

1. Copy the incoming substitution (`dict(subst or {})`) so the caller's
   dictionary is never modified.
2. Return `None` if the predicates differ.
3. Return `None` if the argument counts differ.
4. Walk argument pairs left to right.
5. If an argument is a variable already bound in the substitution, follow the
   binding chain (`?a → ?b → "x"`) until a constant or an unbound variable.
6. If the resolved values are equal, continue.
7. If the pattern side is still an unbound variable, bind it to the other side.
8. Otherwise, if the fact side is an unbound variable, bind it to the pattern
   side. This makes `unify` symmetric.
9. If two different constants meet, return `None`.
10. If every pair matches, return the new substitution dictionary.

Trace:

```text
subst = {}
pair 1: ?repo  vs "aj005px/raccoon-os" → bind ?repo
pair 2: ?owner vs "aj005px"            → bind ?owner
result = {"?repo": "aj005px/raccoon-os", "?owner": "aj005px"}
```

Consistency example:

```text
unify(pair(?x, ?x), pair("a", "b"), {})
pair 1: bind ?x → "a"
pair 2: ?x resolves to "a"; "a" != "b"  → return None
```

## 4. `forward_chain()` — actual implementation

**Purpose:** data-driven inference. Start from all facts, fire every rule whose
body is satisfied, add the conclusions, and repeat until no new fact appears.

Return value: `ForwardResult(derived_facts, rules_fired, iterations)`.

Algorithm:

1. Put all input facts in a working list `known`.
2. Build `known_keys`, a set of `(predicate, args)` keys, to detect duplicates.
3. Repeat up to `max_iterations`:
   - For each rule, call `_match_body(rule.body, known, {})` to find every
     substitution that satisfies the whole body.
   - Apply each substitution to the rule head.
   - Skip conclusions that still contain variables (unsafe rule).
   - Skip conclusions already in `known_keys`.
   - Otherwise create a derived `Fact` with id `D{n}_{rule_id}` and source
     `derived by rule {rule_id}`, append it, and mark the rule as fired.
4. Stop when a full pass adds nothing (fixed point) or `max_facts` is reached.

`_match_body` is a recursive AND-search:

```text
match_body([], facts, subst)        → [subst]
match_body([first, ...rest], ...)  → for every fact:
                                        new = unify(first, fact, subst)
                                        if new: recurse on rest with new
```

On the real knowledge base, forward chaining takes 2 iterations and derives 56
facts. All 18 rules fire.

Example trace with `parent(a,b)`, `parent(b,c)`:

```text
Pass 1: R1 parent → ancestor(a,b), ancestor(b,c)
        R2 parent + ancestor → ancestor(a,c)
Pass 2: no new fact → stop
```

## 5. `backward_chain()` — actual implementation

**Purpose:** goal-driven inference. Prove one goal from facts or rules and build
a proof tree.

Return value: `InferenceResult(status, goal, bindings, proof, rules_fired,
facts_used, missing, message)`.

Algorithm:

1. Copy `subst` into `current_subst` and `visited` into `seen`.
2. Stop with `unknown` if `max_depth <= 0`.
3. Apply the current substitution to the goal.
4. Stop with `unknown` if the goal key is already in `seen` (cycle).
5. Mark the goal key as seen.
6. **Direct fact case:** for every fact, try
   `unify(active_goal, fact.atom, current_subst)`. On success, return `proved`
   with a leaf `ProofNode` whose note is `fact:<id>`.
7. **Rule case:** for every rule, try
   `unify(rule.head, active_goal, current_subst)`. If it fails, skip the rule.
8. For each body condition, apply the accumulated substitution, then call
   `backward_chain` recursively with `max_depth - 1` and `next_seen`.
9. If a condition fails, this rule branch fails; remember any missing items.
10. If every condition is proved, build a rule `ProofNode` with children,
    substitution, and rule explanation. Return `proved`.
11. If no branch works, return `missing` when conditions were missing, else
    `unknown`.

### Important binding-propagation detail

When a body condition is proved, the parent must merge only the bindings for
variables that actually occur in that condition. Internal variables created
inside a child rule must not leak into the next sibling condition.

Example: rule R07 asks for `provider_supported(RepoRAG, "Ollama")` and then
`provider_supported(RepoRAG, "Gemini")`. The first child uses R03, which
introduces `?provider = "Ollama"`. If that internal binding leaked, the second
child would try to unify `?provider` with `"Gemini"` and fail.

The implementation therefore does:

```python
for variable in instantiated.args:
    if is_variable(variable) and variable in child.bindings:
        accumulated[variable] = _resolve_value(variable, child.bindings)
```

This was a real bug found during testing and fixed. It is a good viva talking
point.

### Real proof tree (YES)

Query: `is RepoRAG llm powered` → goal `llm_powered('RepoRAG')`

```text
llm_powered('RepoRAG')                     [rule R06, {?app: RepoRAG}]
└── provider_supported('RepoRAG','Ollama') [rule R03, {?app: RepoRAG, ?provider: Ollama}]
    └── uses_provider('RepoRAG','Ollama')  [fact F013]
```

### Real proof tree (recursive)

Query: `is Movie-Recommender written in python`
→ goal `repo_is_python('aj005px/Movie-Recommender')`

```text
repo_is_python('aj005px/Movie-Recommender')          [rule R17, {?repo: ...}]
└── repo_supports_language('...','python')           [rule R16, {?repo: ..., ?lang: python}]
    └── repo_language_count('...','python',1)        [fact F048]
```

### Real proof tree (multi-condition YES)

Query: `does RepoRAG support multiple providers`
→ goal `multi_provider_support('RepoRAG')`

```text
multi_provider_support('RepoRAG')                      [rule R07, {?app: RepoRAG}]
├── provider_supported('RepoRAG','Ollama')             [rule R03]
│   └── uses_provider('RepoRAG','Ollama')              [fact F013]
└── provider_supported('RepoRAG','Gemini')             [rule R03]
    └── uses_provider('RepoRAG','Gemini')              [fact F014]
```

### Real NO result

Query: `is raccoon-os large`

```text
Fact: repo_file_count('aj005px/raccoon-os', 1)
Policy: indexed files >= 100 means "large"
1 < 100 → NO
```

The numeric threshold is a dialogue policy because the rule language has no
arithmetic operators. The supporting fact is still shown.

Query: `is raccoon-os written in python` → the backward prover tries R17 → R16
→ `repo_language_count(raccoon-os, python, ?n)`, finds no such fact
(raccoon-os has only markdown), and returns NO.

## 6. All 18 implemented rules

Every rule is in `knowledge/rules.json`. Every head variable also appears in the
body (safety check in `kb.py`).

| ID | Head (conclusion) | Body (conditions) | Grounding facts |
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

R04–R07 depend on R03; R10 depends on R02; R17–R18 depend on R16. That is why
both forward and backward chaining demonstrate recursion/multi-step inference.

## 7. Variable substitution — real examples

A substitution maps variables to values:

```text
{?repo: "aj005px/Movie-Recommender", ?lang: "python"}
```

Applying it:

```text
repo_language_count(?repo, ?lang, ?count)
→ repo_language_count("aj005px/Movie-Recommender", "python", ?count)
```

Chained substitution:

```text
subst = {?a: ?b, ?b: "x"}
resolve ?a → ?b → "x"
```

In a rule proof, the substitution is printed in every proof node so the marker
can see exactly which value each variable received.

## 8. Dialogue integration

`engine/dialogue.py` maps recognised yes/no questions to inference goals. It does
not let the intent classifier decide rule questions alone; it has a dedicated
`_parse_rule_question()` that checks clear cue phrases.

Examples of goal mappings:

| User question | Goal sent to `backward_chain` |
|---|---|
| is RepoRAG llm powered | `llm_powered("RepoRAG")` |
| does RepoRAG support multiple providers | `multi_provider_support("RepoRAG")` |
| is phase 2 offline capable | `offline_capable("Phase 2")` |
| does RepoRAG have an API | `api_available("RepoRAG")` |
| does RepoRAG support authentication | `auth_not_supported("RepoRAG")` (answer flips to NO) |
| is Movie-Recommender indexed | `repo_is_indexed("aj005px/Movie-Recommender")` |
| is Movie-Recommender written in python | `repo_is_python("aj005px/Movie-Recommender")` |
| is raccoon-os large | threshold policy on `repo_file_count` |

If a repository is missing, the dialogue layer stores the pending rule request
and asks a follow-up question:

```text
User: is it indexed
Bot:  Which repository do you mean? 1. ... 2. ...
User: raccoon-os
Bot:  YES — repo_is_indexed('aj005px/raccoon-os') is proved.
```

Unmapped rule questions return a safe `unsupported` answer and never guess.

## 9. Twenty likely viva questions with answers

1. **What is unification?**
   Finding a substitution that makes two logical expressions identical.

2. **What is a substitution?**
   A mapping from variables to values/terms, e.g. `{?x: "a"}`.

3. **Why do variables start with `?`?**
   It distinguishes variables from constants: `?repo` vs `"main"`.

4. **What does `unify` return on failure?**
   `None`.

5. **Why copy the substitution?**
   To avoid side effects; the caller's dictionary must not change.

6. **What is forward chaining?**
   Data-driven inference: start from facts, fire rules, add conclusions, repeat
   until a fixed point.

7. **What is backward chaining?**
   Goal-driven inference: start from the query and recursively prove sub-goals.

8. **Why use a fixed-point loop in forward chaining?**
   A rule may need a fact produced earlier in the same or a later pass.

9. **How do you prevent infinite loops?**
   `max_iterations` and `max_facts` in forward chaining; `visited` and
   `max_depth` in backward chaining.

10. **What is a proof tree?**
    A tree of facts and rules showing why a conclusion holds, including
    substitutions.

11. **Difference between a fact and a rule?**
    A fact is unconditional ground knowledge; a rule is a conditional implication
    with variables.

12. **What is a safe rule?**
    Every head variable appears in the body, so a fired conclusion is ground.

13. **Why keep facts and rules in JSON?**
    They are data, not code; the engine stays generic and testable.

14. **How does the chatbot avoid inventing answers?**
    It answers only from facts or proved rules; otherwise it returns `missing` or
    `unsupported`.

15. **What is the closed-world assumption?**
    Treating "not proved" as "false". Phase 2 uses it only for KB-complete
    predicates such as "is this repository indexed"; it is documented in the
    answer text.

16. **What is TF-IDF cosine used for?**
    Intent recognition over short example questions, using only the standard
    library.

17. **How is a missing repository handled?**
    The dialogue layer stores the pending rule/intent and asks a follow-up; a
    number or name resolves it.

18. **What does `Why?` use?**
    The stored `proof_text` and facts from the previous rule answer.

19. **Why is the app offline?**
    Standard library only, local JSON and local SQLite, no network clients, no
    LLM/API calls. `test_offline.py` enforces this statically. The only
    exception is the optional GitHub import, which shells out to `git clone`;
    local folder/ZIP import and all querying stay offline.

20. **What was the hardest bug?**
    Variable leakage between sibling body conditions. Internal child bindings
    must be projected back to the variables of the condition being proved.

21. **How does dynamic repository import work?**
    The API receives a source type and source. GitHub URLs are validated, then
    `git clone --depth 1` runs with an argument list and prompts disabled.
    Local folders are read in place; ZIPs are safely extracted. The indexer
    walks the tree, applies exclusions, reads text, extracts symbols and
    dependency manifests, and writes rows to `phase2_*` tables in
    `data/reporag.db`.

22. **How do you prevent command injection and path traversal?**
    Git is called with a list and `shell=False`, never a shell string. URLs must
    be `https://github.com/<owner>/<repo>` with safe name characters. Paths are
    normalised, `..` is rejected in ZIP entries, and absolute ZIP paths are
    rejected.

23. **How are imported repositories kept separate?**
    Each has a `repo_id` (`github:owner/repo`, `local:name`, `zip:name`), and
    its dynamic facts all carry that id as their first argument. The dialogue
    builds a per-repository knowledge base and reuses the same 18 rules, so no
    proof can mix repositories or the frozen snapshot.

24. **What happens when there is no evidence?**
    Query handlers return `missing` with an explicit "I will not guess" message.
    Detailed questions about a frozen-snapshot repository explain that only
    counts were stored and suggest importing it.

## 10. Five tracing exercises with solutions

### Exercise 1 — unify constants

```text
unify(repo("a"), repo("a"), {})
```

Solution: predicates and arity match, `"a" == "a"`, return `{}`.

### Exercise 2 — unify a bound variable

```text
unify(repo(?x), repo("a"), {"?x": "b"})
```

Solution: `?x` resolves to `"b"`, `"b" != "a"`, return `None`.

### Exercise 3 — forward chaining

Facts: `p(a)`. Rule: `q(?x) :- p(?x)`. What is derived?

Solution: one pass fires the rule and derives `q(a)`; the next pass adds nothing.

### Exercise 4 — backward chaining

Goal: `q(a)`. Facts: `p(a)`. Rule: `q(?x) :- p(?x)`.

Solution:

```text
q(a)        [rule R1, {?x: a}]
└── p(a)    [fact F1]
```

### Exercise 5 — cycle guard

Rule: `loop(?x) :- loop(?x)`. Goal: `loop(a)`.

Solution: without a guard this recurses forever. With `visited`, the second
visit to `loop(a)` is rejected, so the goal is not proved.

## 11. Phase 1 RAG vs Phase 2 rule-based

| Aspect | Phase 1 (RAG) | Phase 2 (rules) |
|---|---|---|
| Knowledge | Source chunks + embeddings | Curated facts + IF-THEN rules |
| Answering | LLM generates text from context | Inference engine proves a goal |
| Internet | Needed for indexing; Gemini needs it | Never needed |
| Cost | Possible LLM/API cost | Zero |
| Explanation | Citations to chunks | Proof tree and facts used |
| Risk | May hallucinate | Never invents; says "cannot prove" |
| Best for | Open-ended code explanation | Verifiable, narrow questions |

Combining them: use Phase 2 for verifiable rule questions and Phase 1 for
open-ended code understanding. Phase 2 can also validate a Phase 1 claim before
it is shown.

## 12. Faculty demonstration (about 8–10 minutes)

1. **Show the boundary.** Phase 1 on port 8000, Phase 2 on port 8001. Say
   clearly: "Phase 2 makes no LLM calls. The frozen knowledge base is fully
   offline; a GitHub import uses `git clone` once, and local imports need no
   network at all."
2. **Disconnect the network.** Run `python -m phase2`, open the UI. (Do this
   before any GitHub import, or import a local folder instead.)
3. **Show a direct fact answer.** "list repositories", then "how many files does
   Movie-Recommender have".
4. **Show missing information.** Ask "is it indexed"; show the follow-up; reply
   "raccoon-os".
5. **Show a YES proof.** Ask "does RepoRAG support multiple providers", then
   press `Why?`. Point at R07, R03, F013, F014, and the substitutions.
6. **Show a recursive proof.** Ask "is Movie-Recommender written in python";
   point at R17 → R16 → F048.
7. **Show a NO case.** Ask "is raccoon-os large" (1 file < 100) or "is
   raccoon-os written in python" (only markdown facts).
8. **Show a safe refusal.** Ask "is this repository eligible by the rules" or
   "what is the capital of France".
9. **Import a local folder.** Use the Add repository panel with a small local
   project. Show progress reach 100, then ask "show the structure of <name>" and
   "explain file <path>". Emphasise this needed no network.
10. **Show a duplicate error.** Try importing the same folder again; the UI
    reports a duplicate.
11. **Open `facts.json` and `rules.json`.** Prove knowledge is data, not
    hardcoded answers.
12. **Run the tests live.** `pytest phase2/tests -q` → **149 passed**; Phase 1
    tests → **3 passed**.
13. **Trace one `unify` call on paper.** Use the `repo_owner` example in
    section 3.

Keep the demo under ten minutes. Rehearse the YES, recursive YES, NO, and
missing-information cases.
