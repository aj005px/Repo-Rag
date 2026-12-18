"""Conversation state, follow-up questions, direct facts and rule proofs.

The dialogue layer is deliberately conservative:

- It answers only from facts or rules in the knowledge base.
- If a repository name is missing, it asks for it.
- If a fact or proof is absent, it says so instead of guessing.
- Rule questions run :func:`backward_chain` and return a proof trace that the
  ``why`` command can repeat in full.
"""

import re
import time
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any, Dict, List, Optional, Tuple

from phase2.engine.explain import explain_facts, explain_result
from phase2.engine.inference import backward_chain, engine_status
from phase2.engine.intent import IntentMatch, IntentRecognizer
from phase2.engine.kb import KnowledgeBase
from phase2.engine.repository import (
    QueryAnswer,
    RepositoryManager,
    RepositoryRecord,
)
from phase2.engine.terms import Atom, Fact, Value

REPO_INTENTS = {
    "repo_file_count",
    "repo_chunk_count",
    "repo_owner",
    "repo_description",
    "repo_language",
}
# These intents need an imported (dynamic) repository index rather than the
# frozen Phase 1 facts. They are additive: the original fact intents still work
# for both the static snapshot and dynamically imported repositories.
DYNAMIC_INTENTS = {
    "repo_structure",
    "repo_list_directory",
    "repo_find_files",
    "repo_explain_file",
    "repo_find_symbols",
    "repo_architecture",
    "repo_dependencies",
}
REPO_RANKING_INTENTS = {"repo_most_files", "repo_most_chunks"}
META_INTENTS = {"why", "help", "reset"}

# Deterministic policy thresholds used by the dialogue layer. The rule language
# has no arithmetic, so "large" and "many chunks" are evaluated here and the
# supporting fact is shown in the proof.
LARGE_FILE_THRESHOLD = 100
MANY_CHUNK_THRESHOLD = 100

# The frozen knowledge base describes one application.
APP_NAME = "RepoRAG"


@dataclass
class Session:
    session_id: str
    history: List[Dict[str, str]] = field(default_factory=list)
    pending_intent: Optional[str] = None
    pending_rule_predicate: Optional[str] = None
    pending_rule_extra: Tuple[Value, ...] = ()
    pending_rule_threshold: Optional[str] = None
    pending_rule_negated: bool = False
    # Dynamic-intent questions keep their original wording so that a follow-up
    # reply containing only the repository name can still extract the path or
    # file name that the user asked about.
    pending_message: Optional[str] = None
    last_repo: Optional[str] = None
    last_result: Optional[Dict[str, Any]] = None


@dataclass
class RuleRequest:
    """A question that should be answered by the inference engine."""

    predicate: str
    args: Tuple[Value, ...] = ()
    needs_repo: bool = False
    threshold: Optional[str] = None
    expect_false_when_proved: bool = False


class DialogueManager:
    def __init__(
        self,
        kb: KnowledgeBase,
        recognizer: IntentRecognizer,
        repository_manager: Optional[RepositoryManager] = None,
    ):
        self.kb = kb
        self.recognizer = recognizer
        # Optional dynamic index. When omitted, Phase 2 behaves exactly like the
        # original frozen-snapshot assistant, which keeps old tests valid.
        self.repositories = repository_manager
        self.sessions: Dict[str, Session] = {}
        self._facts_by_id = {fact.id: fact for fact in kb.facts}

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def handle(self, session_id: str, message: str) -> Dict[str, Any]:
        start = time.perf_counter()
        result = self._handle(session_id, message)
        result["duration_ms"] = round((time.perf_counter() - start) * 1000.0, 2)
        return result

    def _handle(self, session_id: str, message: str) -> Dict[str, Any]:
        session = self.sessions.setdefault(session_id, Session(session_id))
        text = (message or "").strip()
        session.history.append({"role": "user", "content": text})

        if not text:
            return self._respond(
                session,
                IntentMatch("unsupported", 0.0, "empty"),
                "Please type a question.",
                status="unsupported",
            )

        match = self.recognizer.classify(text)

        # Meta commands always work, even while a follow-up is pending.
        if match.intent in META_INTENTS:
            if match.intent == "reset":
                return self._reset(session)
            if match.intent == "help":
                return self._help(session, match)
            return self._why(session, match)

        if session.pending_intent:
            repo = self._resolve_repo(text)
            if repo:
                intent = session.pending_intent
                original = session.pending_message or text
                if intent == "rule_question":
                    request = RuleRequest(
                        predicate=session.pending_rule_predicate or "",
                        args=session.pending_rule_extra,
                        needs_repo=True,
                        threshold=session.pending_rule_threshold,
                        expect_false_when_proved=session.pending_rule_negated,
                    )
                    self._clear_pending_rule(session)
                    session.pending_intent = None
                    session.pending_message = None
                    return self._answer_rule_request(session, match, request, repo)
                if intent in DYNAMIC_INTENTS:
                    session.pending_intent = None
                    session.pending_message = None
                    return self._answer_dynamic_intent(
                        session, match, intent, repo, original
                    )
                if match.intent in REPO_INTENTS and match.intent != intent:
                    intent = match.intent
                session.pending_intent = None
                session.pending_message = None
                return self._answer_repo_intent(session, match, intent, repo)
            if match.intent in REPO_INTENTS:
                # The user started a different repository question. Ask for the
                # repository again, but keep the newer intent.
                session.pending_intent = match.intent
                session.pending_message = text
            elif match.intent in DYNAMIC_INTENTS:
                session.pending_intent = match.intent
                session.pending_message = text
            return self._ask_for_repo(session, match, session.pending_intent)

        # Rule questions are checked before the keyword intents so that a
        # yes/no capability question is not mistaken for a "list" question.
        rule_response = self._maybe_answer_rule(session, match, text)
        if rule_response is not None:
            return rule_response

        if match.intent == "greeting":
            return self._greeting(session, match)
        if match.intent == "list_repositories":
            return self._list_repositories(session, match)
        if match.intent in REPO_INTENTS:
            repo = self._resolve_repo(text) or session.last_repo
            if not repo:
                session.pending_intent = match.intent
                session.pending_message = text
                return self._ask_for_repo(session, match, match.intent)
            return self._answer_repo_intent(session, match, match.intent, repo)
        if match.intent in DYNAMIC_INTENTS:
            repo = self._resolve_repo(text) or session.last_repo
            if not repo:
                session.pending_intent = match.intent
                session.pending_message = text
                return self._ask_for_repo(session, match, match.intent)
            return self._answer_dynamic_intent(session, match, match.intent, repo, text)
        if match.intent in REPO_RANKING_INTENTS:
            return self._answer_repo_ranking(session, match, match.intent)
        if match.intent in {
            "project_technology",
            "project_features",
            "project_endpoints",
            "project_limitations",
            "project_providers",
            "offline_status",
            "phase_comparison",
        }:
            return self._answer_project_intent(session, match, match.intent)
        if match.intent == "rule_question":
            return self._rule_unmapped(session, match)
        return self._unsupported(session, match)

    def reset(self, session_id: str) -> Dict[str, Any]:
        session = self.sessions.setdefault(session_id, Session(session_id))
        return self._reset(session)

    # ------------------------------------------------------------------
    # Rule questions
    # ------------------------------------------------------------------
    def _maybe_answer_rule(
        self, session: Session, match: IntentMatch, text: str
    ) -> Optional[Dict[str, Any]]:
        """Return a rule answer, or ``None`` when this is not a rule question."""
        request = self._parse_rule_question(text)
        if request is None:
            return None

        repo: Optional[str] = None
        if request.needs_repo:
            repo = self._resolve_repo(text)
            if (
                not repo
                and session.last_repo
                and re.search(r"\b(it|that|this)\b", _normalize(text))
            ):
                repo = session.last_repo
            if not repo:
                session.pending_intent = "rule_question"
                session.pending_rule_predicate = request.predicate
                session.pending_rule_extra = request.args
                session.pending_rule_threshold = request.threshold
                session.pending_rule_negated = request.expect_false_when_proved
                return self._ask_for_repo(session, match, "rule_question")
            session.last_repo = repo

        return self._answer_rule_request(session, match, request, repo)

    def _answer_rule_request(
        self,
        session: Session,
        match: IntentMatch,
        request: RuleRequest,
        repo: Optional[str],
    ) -> Dict[str, Any]:
        if request.threshold:
            if not repo:
                return self._ask_for_repo(session, match, "rule_question")
            return self._answer_threshold(session, match, repo, request.threshold)

        args: Tuple[Value, ...]
        if request.needs_repo:
            if not repo:
                return self._ask_for_repo(session, match, "rule_question")
            args = (repo, *request.args)
        else:
            args = request.args

        goal = Atom(request.predicate, args)
        # Dynamic repositories keep their own facts. Rules are the same 18
        # domain rules, so imported repositories are proved without ever
        # mixing their facts with the frozen snapshot.
        repo_kb = self._kb_for(repo)
        result = backward_chain(goal, repo_kb.facts, repo_kb.rules)
        facts = self._facts_by_ids(result.facts_used)

        if result.status == "proved":
            proof_text = explain_result(result)
            rules = ", ".join(result.rules_fired) if result.rules_fired else "none"
            if request.expect_false_when_proved:
                answer = (
                    f"NO — {goal} is proved, so the capability is NOT supported.\n"
                    f"Rule(s) fired: {rules}.\n"
                    f"Facts used: {self._format_fact_ids(result.facts_used)}\n"
                    "Ask 'why' for the full proof tree."
                )
            else:
                answer = (
                    f"YES — {goal} is proved.\n"
                    f"Rule(s) fired: {rules}.\n"
                    f"Facts used: {self._format_fact_ids(result.facts_used)}\n"
                    f"Substitution: {result.bindings if result.bindings else '{}'}\n"
                    "Ask 'why' for the full proof tree."
                )
            return self._respond(
                session,
                match,
                answer,
                status="answered",
                facts=facts,
                rules_fired=result.rules_fired,
                proof=result.proof.to_dict() if result.proof else None,
                proof_text=proof_text,
                goal=goal.to_json(),
                bindings=result.bindings,
            )

        # Not proved.
        proof_text = explain_result(result)
        if request.expect_false_when_proved:
            answer = (
                "I could not prove the negative rule, so I cannot give a reliable "
                "YES or NO. The knowledge base does not contain enough information.\n"
                "I will not guess."
            )
            status = "unsupported"
        else:
            answer = (
                f"NO — I could not prove {goal} from the 84 verified facts and the "
                "current rules.\n"
                f"Reason: {result.message or 'No matching fact or rule.'}\n"
                "I will not guess. Ask 'why' to see what was attempted."
            )
            status = "answered"

        return self._respond(
            session,
            match,
            answer,
            status=status,
            facts=facts,
            rules_fired=result.rules_fired,
            proof_text=proof_text,
            goal=goal.to_json(),
            bindings=result.bindings,
        )

    def _answer_threshold(
        self, session: Session, match: IntentMatch, repo: str, threshold: str
    ) -> Dict[str, Any]:
        large = threshold == "large"
        predicate = "repo_file_count" if large else "repo_chunk_count"
        fact = self._kb_for(repo).first_fact(predicate, repo)
        if not fact:
            label = "file count" if large else "chunk count"
            return self._missing_fact(session, match, f"I do not have a {label} for {repo}.")

        count = fact.atom.args[1]
        limit = LARGE_FILE_THRESHOLD if large else MANY_CHUNK_THRESHOLD
        unit = "indexed file" if large else "indexed chunk"
        noun_plural = unit + "s"
        adjective = "large" if large else "many chunks"
        passed = count >= limit
        display = _count_text(count, unit)

        if passed:
            answer = (
                f"YES — {repo} has {display}, which meets the threshold of "
                f"{limit} used for '{adjective}'.\n"
                "Ask 'why' for the supporting fact and policy."
            )
        else:
            answer = (
                f"NO — {repo} has {display}, which is below the threshold of "
                f"{limit} used for '{adjective}'.\n"
                "Ask 'why' for the supporting fact and policy."
            )

        proof_text = (
            explain_facts([fact])
            + f"\nThreshold policy: {noun_plural} >= {limit} means '{adjective}'."
        )
        return self._respond(
            session,
            match,
            answer,
            status="answered",
            facts=[fact],
            proof_text=proof_text,
            goal=Atom("repo_is_large" if large else "repo_has_many_chunks", (repo,)).to_json(),
            bindings={"?repo": repo, "?count": count, "?threshold": limit},
        )

    def _parse_rule_question(self, text: str) -> Optional[RuleRequest]:
        """Map a yes/no question to an inference goal.

        Only clearly recognised goals are mapped. Anything else falls through to
        the safe unsupported answer, so the assistant never invents a rule.
        """
        norm = " " + _normalize(text) + " "
        if not _is_yes_no_question(norm):
            return None

        def has(*phrases: str) -> bool:
            return any(f" {phrase} " in norm for phrase in phrases)

        # ----------------------------------------------------------
        # Application / phase capabilities (rules R04-R13)
        # ----------------------------------------------------------
        if has("multi provider", "multiple providers", "both ollama and gemini"):
            return RuleRequest("multi_provider_support", (APP_NAME,))
        if has("llm powered", "llm based", "powered by an llm", "uses an llm", "use an llm"):
            return RuleRequest("llm_powered", (APP_NAME,))
        if has("local llm", "local model", "ollama", "runs locally"):
            return RuleRequest("local_llm_supported", (APP_NAME,))
        if has("cloud llm", "cloud model", "gemini"):
            return RuleRequest("cloud_llm_supported", (APP_NAME,))
        if has("llm provider", "llm providers", "providers supported"):
            return RuleRequest("llm_powered", (APP_NAME,))
        if has("public repo assistant", "public repository assistant", "only public repos", "only public repositories"):
            return RuleRequest("public_repo_assistant", (APP_NAME,))
        if has("reindex", "re index", "real time", "real time updates", "manual update"):
            return RuleRequest("manual_reindex_required", (APP_NAME,))
        if has("authentication", "authorization", "auth support", "login"):
            return RuleRequest("auth_not_supported", (APP_NAME,), expect_false_when_proved=True)
        if has("api available", "have an api", "has an api", "expose an api", "exposes an api", "provide an api", "provides an api"):
            return RuleRequest("api_available", (APP_NAME,))

        # Phase-level facts (rules R08 and R09). Check the indexing question
        # before the broad offline cue so "internet for indexing" wins.
        if has("internet for indexing", "internet to index", "indexing requires internet", "indexing need internet", "indexing needs internet"):
            return RuleRequest("indexing_requires_internet", ("Phase 1",))
        if has("offline", "without internet", "without the internet", "no internet"):
            return RuleRequest("offline_capable", ("Phase 2",))

        # ----------------------------------------------------------
        # Repository properties (rules R14-R18)
        # ----------------------------------------------------------
        if has("many chunks", "lots of chunks", "large number of chunks"):
            return RuleRequest("repo_has_many_chunks", needs_repo=True, threshold="many_chunks")
        if has("large", "big"):
            return RuleRequest("repo_is_large", needs_repo=True, threshold="large")
        if has("indexed", "in the index"):
            return RuleRequest("repo_is_indexed", needs_repo=True)
        if has("documented", "documentation", "has docs", "markdown"):
            return RuleRequest("repo_is_documented", needs_repo=True)
        if has("python repo", "python repository", "written in python", "support python", "supports python"):
            return RuleRequest("repo_is_python", needs_repo=True)
        if has("owned by"):
            owner_match = re.search(r"\bowned by ([a-z0-9_.]+)\b", norm)
            if owner_match:
                return RuleRequest(
                    "repo_owned_by",
                    (owner_match.group(1),),
                    needs_repo=True,
                )
            return None

        return None

    # ------------------------------------------------------------------
    # Intent handlers
    # ------------------------------------------------------------------
    def _greeting(self, session: Session, match: IntentMatch) -> Dict[str, Any]:
        answer = (
            "Hello. I am the RepoRAG Phase 2 assistant. I answer only from a "
            "small verified knowledge base. Try: 'list repositories', "
            "'how many files does Movie-Recommender have', or "
            "'is RepoRAG llm powered'."
        )
        return self._respond(session, match, answer, status="answered")

    def _help(self, session: Session, match: IntentMatch) -> Dict[str, Any]:
        lines = [
            "I can answer direct questions about:",
            "- the repositories in the frozen Phase 1 index and imported repositories",
            "- file and chunk counts for each repository",
            "- repository owners, descriptions and languages",
            "- an imported repository's structure, directories, files, symbols and dependencies",
            "- RepoRAG technology, features, providers, endpoints and limitations",
            "- Phase 1 vs Phase 2 information",
            "",
            "For imported repositories, try:",
            "- show the structure of owner/repo",
            "- list the src directory in owner/repo",
            "- find files matching *.py in owner/repo",
            "- explain file src/app.py in owner/repo",
            "- find functions named main in owner/repo",
            "- summarize the architecture of owner/repo",
            "- what dependencies does owner/repo use",
            "",
            "I can also prove YES/NO rule questions, for example:",
            "- is RepoRAG llm powered",
            "- does RepoRAG support multiple providers",
            "- is phase 2 offline capable",
            "- does RepoRAG have an API",
            "- is raccoon-os large",
            "- is raccoon-os indexed",
            "- is Movie-Recommender written in python",
            "",
            "Commands: 'why', 'help', 'reset', 'list repositories'.",
        ]
        return self._respond(session, match, "\n".join(lines), status="answered")

    def _why(self, session: Session, match: IntentMatch) -> Dict[str, Any]:
        last = session.last_result
        if not last:
            return self._respond(
                session,
                match,
                "There is no previous answer to explain. Ask a question first.",
                status="missing",
            )
        facts = self._facts_from_last(last)
        if last.get("proof_text"):
            return self._respond(
                session,
                match,
                last["proof_text"],
                status="explained",
                facts=facts,
            )
        if last.get("status") == "rule_pending":
            answer = (
                "I did not prove an answer. The question needs a rule that is not "
                "mapped in dialogue.py. I will not guess a proof."
            )
        elif facts:
            answer = explain_facts(facts)
        else:
            answer = (
                "The previous answer did not use a knowledge-base fact, so there is "
                "no fact-level proof to show."
            )
        return self._respond(
            session,
            match,
            answer,
            status="explained",
            facts=facts,
        )

    def _list_repositories(self, session: Session, match: IntentMatch) -> Dict[str, Any]:
        repos = self.kb.repositories()
        imported = self._imported_records()
        if not repos and not imported:
            return self._respond(
                session,
                match,
                "The knowledge base contains no indexed repositories.",
                status="missing",
            )
        lines = ["The frozen Phase 1 index contains these repositories:"]
        facts: List[Fact] = []
        if repos:
            for index, repo in enumerate(repos, start=1):
                files = self.kb.first_fact("repo_file_count", repo)
                chunks = self.kb.first_fact("repo_chunk_count", repo)
                file_text = _count_text(files.atom.args[1], "file") if files else "?"
                chunk_text = _count_text(chunks.atom.args[1], "chunk") if chunks else "?"
                lines.append(f"{index}. {repo} — {file_text}, {chunk_text}")
                facts.extend(fact for fact in (files, chunks) if fact)
        else:
            lines.append("(none)")
        if imported:
            lines.append("")
            lines.append("Imported repositories (dynamic local index):")
            for record in imported:
                lines.append(
                    f"- {record.full_name} — {_count_text(record.file_count, 'file')}, "
                    f"{_count_text(record.chunk_count, 'chunk')} "
                    f"[{record.repo_id}]"
                )
                facts.extend(self._kb_for(record.repo_id).facts[:2])
        return self._respond(session, match, "\n".join(lines), status="answered", facts=facts)

    def _answer_repo_intent(
        self, session: Session, match: IntentMatch, intent: str, repo: str
    ) -> Dict[str, Any]:
        session.last_repo = repo
        session.pending_intent = None
        session.pending_message = None
        repo_kb = self._kb_for(repo)

        if intent == "repo_file_count":
            fact = repo_kb.first_fact("repo_file_count", repo)
            if not fact:
                return self._missing_fact(session, match, f"I do not have a file count for {repo}.")
            return self._respond(
                session,
                match,
                f"{repo} has {_count_text(fact.atom.args[1], 'indexed file')}.",
                status="answered",
                facts=[fact],
            )

        if intent == "repo_chunk_count":
            fact = repo_kb.first_fact("repo_chunk_count", repo)
            if not fact:
                return self._missing_fact(session, match, f"I do not have a chunk count for {repo}.")
            return self._respond(
                session,
                match,
                f"{repo} has {_count_text(fact.atom.args[1], 'indexed chunk')}.",
                status="answered",
                facts=[fact],
            )

        if intent == "repo_owner":
            fact = repo_kb.first_fact("repo_owner", repo)
            if not fact:
                return self._missing_fact(session, match, f"I do not have an owner for {repo}.")
            return self._respond(
                session,
                match,
                f"{repo} is owned by {fact.atom.args[1]}.",
                status="answered",
                facts=[fact],
            )

        if intent == "repo_description":
            fact = repo_kb.first_fact("repo_description", repo)
            if not fact:
                return self._missing_fact(
                    session,
                    match,
                    f"I do not have a description for {repo} in my knowledge base.",
                )
            return self._respond(
                session,
                match,
                f"{repo}: {fact.atom.args[1]}",
                status="answered",
                facts=[fact],
            )

        if intent == "repo_language":
            facts = repo_kb.find_facts("repo_language_count", repo, None, None)
            if not facts:
                return self._missing_fact(
                    session, match, f"I do not have language information for {repo}."
                )
            parts = [
                f"{fact.atom.args[1]} ({fact.atom.args[2]} file{'s' if fact.atom.args[2] != 1 else ''})"
                for fact in facts
            ]
            return self._respond(
                session,
                match,
                f"{repo} has indexed files in these languages: {', '.join(parts)}.",
                status="answered",
                facts=facts,
            )

        return self._unsupported(session, match)

    def _answer_dynamic_intent(
        self,
        session: Session,
        match: IntentMatch,
        intent: str,
        repo: str,
        text: str,
    ) -> Dict[str, Any]:
        """Answer a structure/file/symbol question from an imported index."""
        session.last_repo = repo
        session.pending_intent = None
        session.pending_message = None

        if self.repositories is None:
            return self._missing_fact(
                session,
                match,
                "Detailed file content needs an imported repository index. "
                "Use the Import Repository panel to add a GitHub URL, local "
                "folder or ZIP, then ask again.",
            )
        record = self.repositories.get_repository(repo)
        if record is None:
            return self._missing_fact(
                session,
                match,
                f"Detailed file content is available only for repositories imported "
                f"with the Import Repository panel. {repo} is in the frozen Phase 1 "
                f"snapshot, which stores counts but not file contents. Import it as a "
                f"GitHub URL, local folder or ZIP to query its structure and files.",
            )

        cleaned = self._strip_repo_tokens(text, record)
        if intent == "repo_structure":
            answer = self.repositories.structure(repo)
        elif intent == "repo_list_directory":
            answer = self.repositories.list_directory(
                repo, self._extract_directory(cleaned)
            )
        elif intent == "repo_find_files":
            answer = self.repositories.find_files(
                repo, self._extract_file_query(cleaned)
            )
        elif intent == "repo_explain_file":
            answer = self.repositories.explain_file(
                repo, self._extract_file_path(cleaned)
            )
        elif intent == "repo_find_symbols":
            answer = self.repositories.find_symbols(
                repo,
                self._extract_symbol_query(cleaned),
                self._extract_symbol_kind(cleaned),
            )
        elif intent == "repo_architecture":
            answer = self.repositories.architecture(repo)
        elif intent == "repo_dependencies":
            answer = self.repositories.dependencies(repo)
        else:
            return self._unsupported(session, match)

        return self._respond(
            session,
            match,
            answer.text,
            status="answered" if answer.status == "answered" else "missing",
            facts=answer.facts,
        )

    def _answer_repo_ranking(
        self, session: Session, match: IntentMatch, intent: str
    ) -> Dict[str, Any]:
        predicate = "repo_file_count" if intent == "repo_most_files" else "repo_chunk_count"
        label = "files" if intent == "repo_most_files" else "chunks"
        facts = self.kb.all_facts(predicate)
        if not facts:
            return self._missing_fact(session, match, f"I do not have repository {label} facts.")
        best_value = max(fact.atom.args[1] for fact in facts)
        winners = [fact for fact in facts if fact.atom.args[1] == best_value]
        names = ", ".join(str(fact.atom.args[0]) for fact in winners)
        answer = f"{names} has the most indexed {label}: {best_value}."
        return self._respond(session, match, answer, status="answered", facts=winners)

    def _answer_project_intent(
        self, session: Session, match: IntentMatch, intent: str
    ) -> Dict[str, Any]:
        if intent == "project_technology":
            facts = self.kb.find_facts("uses_technology", "RepoRAG", None)
            return self._list_answer(session, match, "RepoRAG uses these technologies:", facts)

        if intent == "project_features":
            facts = self.kb.find_facts("has_feature", "RepoRAG", None)
            return self._list_answer(session, match, "RepoRAG has these features:", facts)

        if intent == "project_endpoints":
            facts = self.kb.find_facts("exposes_endpoint", "RepoRAG", None, None)
            if not facts:
                return self._missing_fact(session, match, "I do not have endpoint facts.")
            lines = ["RepoRAG exposes these API endpoints:"]
            lines.extend(
                f"- {fact.atom.args[1]} {fact.atom.args[2]}" for fact in facts
            )
            return self._respond(
                session, match, "\n".join(lines), status="answered", facts=facts
            )

        if intent == "project_limitations":
            facts = self.kb.find_facts("limitation", "RepoRAG", None)
            return self._list_answer(session, match, "RepoRAG has these limitations:", facts)

        if intent == "project_providers":
            facts = self.kb.find_facts("uses_provider", "RepoRAG", None)
            return self._list_answer(session, match, "RepoRAG supports these providers:", facts)

        if intent == "offline_status":
            facts = [
                *self.kb.find_facts("works_offline", "Phase 2", None),
                *self.kb.find_facts("requires_internet_for_indexing", "Phase 1", None),
            ]
            lines = [
                "Phase 2 is designed to work offline: it uses local facts and rules only.",
                "Phase 1 needs internet access to index a GitHub repository. After indexing, "
                "Phase 1 can use local Ollama, but Gemini needs an API connection.",
            ]
            return self._respond(
                session, match, "\n".join(lines), status="answered", facts=facts
            )

        if intent == "phase_comparison":
            facts = self.kb.all_facts("phase")
            lines = ["Phase summary:"]
            for fact in facts:
                lines.append(f"- {fact.atom.args[0]}: {fact.atom.args[1]}.")
            return self._respond(
                session, match, "\n".join(lines), status="answered", facts=facts
            )

        return self._unsupported(session, match)

    def _rule_unmapped(self, session: Session, match: IntentMatch) -> Dict[str, Any]:
        answer = (
            "I recognised a rule question, but I do not have a goal mapping for it. "
            "I answer rule questions about LLM support, providers, offline capability, "
            "API availability, authentication, reindexing, and repository properties. "
            "I will not guess."
        )
        return self._respond(session, match, answer, status="unsupported")

    def _unsupported(self, session: Session, match: IntentMatch) -> Dict[str, Any]:
        answer = (
            "I do not have a fact or rule for that question, so I will not guess. "
            "Try 'help' to see the supported question types, or ask about the indexed repositories."
        )
        return self._respond(session, match, answer, status="unsupported")

    # ------------------------------------------------------------------
    # Follow-up and helper methods
    # ------------------------------------------------------------------
    def _ask_for_repo(
        self, session: Session, match: IntentMatch, intent: Optional[str]
    ) -> Dict[str, Any]:
        choices = self._repo_choices()
        lines = ["Which repository do you mean?"]
        if choices:
            lines.extend(
                f"{index}. {choice['label']}"
                for index, choice in enumerate(choices, start=1)
            )
        else:
            lines.append("(no repositories are available yet)")
        lines.append("You can reply with a number or a repository name.")
        session.pending_intent = intent
        return self._respond(
            session,
            match,
            "\n".join(lines),
            status="follow_up",
            follow_up="Which repository?",
        )

    def _imported_records(self) -> List[RepositoryRecord]:
        if self.repositories is None:
            return []
        return self.repositories.list_repositories()

    def _kb_for(self, repo: Optional[str]) -> KnowledgeBase:
        """Return the isolated knowledge base for a repository.

        Imported repositories use their own dynamic facts. Everything else
        keeps using the frozen Phase 1 knowledge base, so repository-specific
        facts never contaminate each other.
        """
        if repo and self.repositories is not None:
            if self.repositories.get_repository(repo) is not None:
                return self.repositories.knowledge_base(repo)
        return self.kb

    def _repo_choices(self) -> List[Dict[str, Any]]:
        choices: List[Dict[str, Any]] = []
        for repo in self.kb.repositories():
            choices.append(
                {
                    "id": repo,
                    "label": repo,
                    "short": repo.split("/", 1)[-1],
                    "dynamic": False,
                }
            )
        for record in self._imported_records():
            choices.append(
                {
                    "id": record.repo_id,
                    "label": record.full_name,
                    "short": record.name,
                    "dynamic": True,
                }
            )
        return choices

    def _missing_fact(
        self, session: Session, match: IntentMatch, message: str
    ) -> Dict[str, Any]:
        return self._respond(session, match, message, status="missing")

    def _list_answer(
        self, session: Session, match: IntentMatch, heading: str, facts: List[Fact]
    ) -> Dict[str, Any]:
        if not facts:
            return self._missing_fact(session, match, "I do not have that information.")
        lines = [heading]
        lines.extend(f"- {fact.atom.args[-1]}" for fact in facts)
        return self._respond(
            session, match, "\n".join(lines), status="answered", facts=facts
        )

    def _facts_by_ids(self, ids: List[str]) -> List[Fact]:
        facts: List[Fact] = []
        for fact_id in ids:
            fact = self._facts_by_id.get(fact_id)
            if fact is None and self.repositories is not None:
                fact = self.repositories.fact_by_id(fact_id)
            if fact is not None:
                facts.append(fact)
        return facts

    @staticmethod
    def _format_fact_ids(ids: List[str]) -> str:
        return ", ".join(ids) if ids else "none"

    def _resolve_repo(self, text: str) -> Optional[str]:
        normalized = _normalize(text)
        if not normalized:
            return None
        choices = self._repo_choices()
        if not choices:
            return None

        # A bare number (or "number 2") selects from the follow-up list.
        if re.fullmatch(r"(?:number\s+|repo\s+|repository\s+)?\d+", normalized):
            number_match = re.search(r"(\d+)", normalized)
            if number_match:
                index = int(number_match.group(1)) - 1
                if 0 <= index < len(choices):
                    return choices[index]["id"]
        if len(normalized.split()) <= 4:
            for word, index in (
                ("first", 0),
                ("second", 1),
                ("third", 2),
                ("fourth", 3),
            ):
                if re.search(rf"\b{word}\b", normalized) and index < len(choices):
                    return choices[index]["id"]

        # Exact matches first, then the longest substring match so that a
        # short name never steals a more specific repository.
        for choice in choices:
            for value in (choice["id"], choice["label"], choice["short"]):
                if _normalize(value) == normalized:
                    return choice["id"]

        best_choice = None
        best_length = 0
        for choice in choices:
            for value in (choice["id"], choice["label"], choice["short"]):
                value_norm = _normalize(value)
                if not value_norm:
                    continue
                if value_norm in normalized and len(value_norm) > best_length:
                    best_choice = choice
                    best_length = len(value_norm)
        if best_choice is not None:
            return best_choice["id"]

        query_tokens = set(normalized.split())
        best_repo = None
        best_score = 0.0
        for choice in choices:
            name_tokens = set(_normalize(choice["short"]).split())
            if not name_tokens:
                continue
            overlap = len(query_tokens & name_tokens) / len(name_tokens)
            # A small fuzzy boost catches misspellings such as "recommender".
            fuzzy = SequenceMatcher(
                None, normalized, _normalize(choice["short"])
            ).ratio()
            score = max(overlap, fuzzy * 0.5)
            if score > best_score:
                best_repo = choice["id"]
                best_score = score
        if best_score >= 0.5:
            return best_repo
        return None

    # ------------------------------------------------------------------
    # Lightweight slot extraction for dynamic file questions
    # ------------------------------------------------------------------
    @staticmethod
    def _quoted_value(text: str) -> str:
        match = re.search(r"`([^`]+)`|\"([^\"]+)\"|'([^']+)'", text)
        if match:
            return next(group for group in match.groups() if group)
        return ""

    @staticmethod
    def _strip_repo_tokens(text: str, record: RepositoryRecord) -> str:
        cleaned = text
        candidates = [record.source_url, record.repo_id, record.full_name]
        # A GitHub repository name is safe to remove. A local folder name may be
        # a meaningful path word (for example "src"), so leave it in place.
        if record.source_type == "github":
            candidates.append(record.name)
        for token in sorted({item for item in candidates if item}, key=len, reverse=True):
            cleaned = re.sub(re.escape(token), " ", cleaned, flags=re.IGNORECASE)
        return " ".join(cleaned.split())

    def _extract_directory(self, cleaned: str) -> str:
        quoted = self._quoted_value(cleaned)
        if quoted:
            candidate = _safe_path_text(quoted)
            if candidate:
                return candidate
        patterns = (
            r"\b(?:directory|folder|dir)\s+(?:named\s+|called\s+)?([A-Za-z0-9_.\-/]+)",
            r"([A-Za-z0-9_.\-/]+)\s+(?:directory|folder|dir)\b",
            r"\b(?:contents?\s+of|inside|in|under|of)\s+(?:the\s+)?([A-Za-z0-9_.\-/]+)",
        )
        for pattern in patterns:
            for match in re.finditer(pattern, cleaned, re.IGNORECASE):
                candidate = _safe_path_text(match.group(1))
                if candidate:
                    return candidate
        return ""

    def _extract_file_query(self, cleaned: str) -> str:
        quoted = self._quoted_value(cleaned)
        if quoted:
            candidate = _safe_path_text(quoted)
            if candidate:
                return candidate
        match = re.search(
            r"\b(?:matching|named|called|like|contain(?:ing|s)?)\s+"
            r"([A-Za-z0-9_.*?/\-]+)",
            cleaned,
            re.IGNORECASE,
        )
        if match:
            candidate = _safe_path_text(match.group(1))
            if candidate:
                return candidate
        match = re.search(
            r"\b(?:find|locate|search(?:\s+for)?)\s+(?:the\s+)?"
            r"(?:files?|paths?)?\s*(?:named\s+|called\s+|matching\s+)?"
            r"([A-Za-z0-9_.*?/\-]+)?",
            cleaned,
            re.IGNORECASE,
        )
        if match and match.group(1):
            candidate = _safe_path_text(match.group(1))
            if candidate:
                return candidate
        for token in re.findall(r"[A-Za-z0-9_.*?/\-]+", cleaned):
            if "*" in token or "." in token or "/" in token:
                candidate = _safe_path_text(token)
                if candidate:
                    return candidate
        return ""

    def _extract_file_path(self, cleaned: str) -> str:
        quoted = self._quoted_value(cleaned)
        if quoted:
            candidate = _safe_path_text(quoted)
            if candidate:
                return candidate
        match = re.search(
            r"(?:file\s+[`'\"]?|(?:explain|describe|show|what\s+does)\s+"
            r"(?:the\s+)?(?:file\s+)?)([A-Za-z0-9_./\-]+\.[A-Za-z0-9]+)",
            cleaned,
            re.IGNORECASE,
        )
        if match:
            candidate = _safe_path_text(match.group(1))
            if candidate:
                return candidate
        for token in re.findall(r"[A-Za-z0-9_./\-]+", cleaned):
            if "/" in token or re.search(r"\.[A-Za-z0-9]+$", token):
                candidate = _safe_path_text(token)
                if candidate and candidate.lower() not in {"e.g", "i.e", "etc"}:
                    return candidate
        return ""

    _SYMBOL_SKIP = {
        "find",
        "search",
        "list",
        "show",
        "locate",
        "symbol",
        "symbols",
        "function",
        "functions",
        "method",
        "methods",
        "class",
        "classes",
        "interface",
        "interfaces",
        "type",
        "types",
        "struct",
        "structs",
        "enum",
        "enums",
        "trait",
        "traits",
        "in",
        "of",
        "the",
        "named",
        "called",
        "matching",
        "like",
        "all",
        "defined",
        "definition",
        "definitions",
        "for",
        "me",
        "which",
        "are",
        "is",
        "does",
    }

    def _extract_symbol_query(self, cleaned: str) -> str:
        quoted = self._quoted_value(cleaned)
        if quoted:
            candidate = quoted.strip().strip("`'\"")
            if candidate:
                return candidate
        match = re.search(
            r"\b(?:named|called|matching|like)\s+([A-Za-z0-9_*?\-]+)",
            cleaned,
            re.IGNORECASE,
        )
        if match:
            return match.group(1)
        for token in re.findall(r"[A-Za-z0-9_*?\-]+", cleaned):
            if token.lower() in self._SYMBOL_SKIP:
                continue
            return token
        return ""

    @staticmethod
    def _extract_symbol_kind(cleaned: str) -> str:
        lowered = cleaned.lower()
        if re.search(r"\bclasses?\b", lowered):
            return "class"
        if re.search(r"\b(?:functions?|methods?|defs?)\b", lowered):
            return "function"
        if re.search(r"\binterfaces?\b", lowered):
            return "interface"
        if re.search(r"\b(?:types?|structs?|enums?|traits?)\b", lowered):
            return "type"
        return ""

    @staticmethod
    def _clear_pending_rule(session: Session) -> None:
        session.pending_rule_predicate = None
        session.pending_rule_extra = ()
        session.pending_rule_threshold = None
        session.pending_rule_negated = False

    def _reset(self, session: Session) -> Dict[str, Any]:
        session.history.clear()
        session.pending_intent = None
        session.pending_message = None
        self._clear_pending_rule(session)
        session.last_repo = None
        session.last_result = None
        match = IntentMatch("reset", 1.0, "command")
        return self._respond(
            session,
            match,
            "Conversation reset. Ask a new question.",
            status="reset",
        )

    def _respond(
        self,
        session: Session,
        match: IntentMatch,
        answer: str,
        status: str,
        facts: Optional[List[Fact]] = None,
        follow_up: Optional[str] = None,
        rules_fired: Optional[List[str]] = None,
        proof: Optional[Dict[str, Any]] = None,
        proof_text: Optional[str] = None,
        goal: Optional[List[Any]] = None,
        bindings: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        facts = facts or []
        payload: Dict[str, Any] = {
            "session_id": session.session_id,
            "intent": match.intent,
            "intent_confidence": round(match.confidence, 4),
            "intent_method": match.method,
            "status": status,
            "answer": answer,
            "facts_used": [fact.to_dict() for fact in facts],
            "sources": sorted({fact.source for fact in facts if fact.source}),
            "follow_up": follow_up,
            "rules_fired": rules_fired or [],
            "proof": proof,
            "proof_text": proof_text,
            "goal": goal,
            "bindings": bindings or {},
            "engine": engine_status(),
            "can_explain": bool(facts) or bool(proof_text) or status == "rule_pending",
            "duration_ms": 0.0,
        }
        session.history.append({"role": "assistant", "content": answer})
        session.last_result = payload
        return payload

    @staticmethod
    def _facts_from_last(last: Dict[str, Any]) -> List[Fact]:
        facts: List[Fact] = []
        for item in last.get("facts_used", []):
            try:
                facts.append(
                    Fact(
                        id=item["id"],
                        atom=_atom_from_payload(item["atom"]),
                        source=item.get("source", ""),
                        text=item.get("text", ""),
                    )
                )
            except Exception:
                continue
        return facts


def _count_text(count: object, noun: str) -> str:
    """Return e.g. ``1 indexed file`` or ``3 indexed files``."""
    return f"{count} {noun}{'' if count == 1 else 's'}"


def _normalize(text: str) -> str:
    text = text.lower().replace("/", " / ")
    text = re.sub(r"[_\-]+", " ", text)
    text = re.sub(r"[^a-z0-9/ ]+", " ", text)
    return " ".join(text.split())


_PATH_STOPWORDS = {
    "a",
    "an",
    "all",
    "and",
    "are",
    "contents",
    "dir",
    "directory",
    "file",
    "files",
    "folder",
    "for",
    "in",
    "inside",
    "is",
    "it",
    "list",
    "me",
    "of",
    "please",
    "project",
    "repo",
    "repository",
    "show",
    "that",
    "the",
    "this",
    "under",
    "what",
    "which",
}


def _safe_path_text(value: str) -> str:
    """Clean a path-like slot and reject traversal or command-like values."""
    text = (value or "").strip().strip("`'\"")
    text = text.strip(".,:;!?")
    text = text.replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    text = text.strip("/")
    if not text:
        return ""
    parts = [part for part in text.split("/") if part not in {"", "."}]
    if not parts or any(part == ".." for part in parts):
        return ""
    text = "/".join(parts)
    if text.lower() in _PATH_STOPWORDS:
        return ""
    # Reject shell metacharacters and control characters outright.
    if re.search(r"[\x00-\x1f|;&$<>`]", text):
        return ""
    return text


def _is_yes_no_question(normalized_with_spaces: str) -> bool:
    words = normalized_with_spaces.strip().split()
    if not words:
        return False
    return words[0] in {
        "is",
        "are",
        "does",
        "do",
        "can",
        "will",
        "should",
        "has",
        "have",
        "was",
        "were",
    }


def _atom_from_payload(payload: Any):
    from phase2.engine.terms import Atom

    return Atom.from_json(payload)
