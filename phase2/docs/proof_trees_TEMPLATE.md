# Proof Trees (Template — fill in your own results)

> This is a blank structure only. Replace every `<...>` placeholder with your
> real query, facts, rules, substitutions, and result. Do not submit this
> template unchanged.

## Query 1 — YES answer

**Question:** `<your question>`

**Goal:** `<predicate(args)>`

**Expected answer:** `YES`

### Backward chaining tree

```text
<goal>
├── rule <Rxx>: <head>
│   ├── fact <Fxx>: <body atom 1>          substitution {<?x>: <value>}
│   └── fact <Fxx>: <body atom 2>          substitution {<?y>: <value>}
└── ...
```

### Forward chaining trace

```text
Iteration 1: fired <Rxx> -> <derived fact>
Iteration 2: fired <Ryy> -> <derived fact>
Fixed point reached. No new facts.
```

### Substitutions

```text
{ <?x>: <value>, <?y>: <value> }
```

## Query 2 — NO answer

**Question:** `<your question>`

**Goal:** `<predicate(args)>`

**Expected answer:** `NO`

### Backward chaining tree

```text
<goal>
├── tried rule <Rxx>: body condition <atom> has no matching fact
├── tried rule <Ryy>: body condition <atom> has no matching fact
└── no proof found -> DISPROVED / UNKNOWN (state which, and why)
```

### Forward chaining trace

```text
Iteration 1: no rule added a fact for <predicate>.
Fixed point reached. The goal is not in the closure.
```

## Query 3 — `<YES or NO>`

**Question:** `<your question>`

**Goal:** `<predicate(args)>`

### Backward chaining tree

```text
<fill in>
```

### Forward chaining trace

```text
<fill in>
```

## Resolution / CNF proof

Write the clauses, the negation of the goal, and each resolution step here.

```text
Clause 1: <...>
Clause 2: <...>
...
Resolvent: <...>
Conclusion: <...>
```
