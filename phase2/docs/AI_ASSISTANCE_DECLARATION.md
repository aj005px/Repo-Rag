# AI Assistance Declaration

This file records how AI tools were used in Phase 2. It must be included with the
submission and adapted so that it is completely accurate for the team.

## Tool used
- OpenCode coding agent (model `opencode`).

## Faculty guidance
The team confirms that the updated faculty guidance permits AI assistance for the
Phase 2 inference engine (`unify`, `forward_chain`, `backward_chain`) and the
domain rules. This declaration supersedes the older wording in the original
assignment PDF for those parts. If the faculty requires a signed clarification,
attach it to this declaration.

## What AI produced
AI assistance was used for:

- the Phase 2 application scaffold: standard-library HTTP server, browser UI,
  knowledge-base loader, intent recogniser, dialogue manager, explanation
  formatter, and test suite;
- extracting and structuring the 84 verified facts in
  `phase2/knowledge/facts.json`, each with a source;
- implementing `unify()`, `forward_chain()`, and `backward_chain()` in
  `phase2/engine/inference.py`, including cycle/depth guards and proof trees;
- writing the 18 domain rules in `phase2/knowledge/rules.json`;
- connecting rule goals, follow-up questions, proof payloads, and `Why?`
  explanations in `phase2/engine/dialogue.py`;
- fixing the sibling-binding leakage bug in `backward_chain()`;
- writing the tests in `phase2/tests/`;
- writing `phase2/docs/VIVA_PREPARATION.md`, `phase2/docs/QUICK_REVISION.md`,
  and this declaration.

## What the team must verify personally
Before submitting and before the viva, the team must:

1. Read every line of `phase2/engine/inference.py` and be able to explain it.
2. Re-run all tests and confirm the reported numbers:
   - `phase2/tests`: 149 passed (includes 54 dynamic-repository tests).
   - `backend/app/tests/test_github.py`: 3 passed.
3. Trace at least one unification and one proof on paper without looking at the
   code.
4. Check every rule against the facts it claims to use.
5. Confirm that Phase 1 was not modified.
6. Confirm the app runs offline on the demonstration machine. (A GitHub import
   needs internet for `git clone`; local folder/ZIP import and all querying are
   offline.)
7. Add the faculty clarification (if issued) to the report appendix.

## Suggested declaration text

> We used an AI coding assistant (OpenCode, model `opencode`) to help build
> Phase 2, including the three inference functions, the 18 domain rules, the
> dialogue integration, the tests, and the documentation. This use follows the
> updated faculty guidance that permits AI assistance for the inference engine
> and rules. We have read, run, and verified the code and tests, we can explain
> the algorithms and every rule, and we confirm that Phase 1 was not modified.

Edit the wording so it matches what each team member actually did and verified.
