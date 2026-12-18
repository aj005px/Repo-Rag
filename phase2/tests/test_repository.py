"""Tests for dynamic repository import, indexing, persistence and queries.

These tests never use the network. GitHub URL validation is pure string logic,
and local folders/ZIP archives exercise the same indexer that a ``git clone``
produces. The real ``git clone`` path is covered by the URL-construction checks
and the manual integration smoke test documented in the README.
"""

import time
import zipfile
from pathlib import Path

import pytest

from phase2.config import KNOWLEDGE_DIR
from phase2.engine.dialogue import DialogueManager
from phase2.engine.inference import backward_chain
from phase2.engine.intent import IntentRecognizer
from phase2.engine.kb import KnowledgeBase
from phase2.engine.repository import (
    DuplicateRepositoryError,
    ImportJobManager,
    RepositoryLimitError,
    RepositoryLimits,
    RepositoryManager,
    RepositoryValidationError,
    validate_github_url,
)
from phase2.engine.terms import Atom


def make_manager(tmp_path: Path, **limit_overrides) -> RepositoryManager:
    limits = RepositoryLimits(**limit_overrides)
    return RepositoryManager(
        db_path=tmp_path / "phase2-test.db",
        work_dir=tmp_path / "work",
        limits=limits,
    )


def make_repo(root: Path, name: str = "demo") -> Path:
    repo = root / name
    (repo / "src").mkdir(parents=True)
    (repo / "src" / "app.py").write_text(
        '"""Demo application module."""\n\n'
        "class Greeter:\n"
        "    def greet(self):\n"
        '        return "hello"\n\n'
        "def main():\n"
        "    return Greeter()\n",
        encoding="utf-8",
    )
    (repo / "src" / "utils.js").write_text(
        "export function helper(value) {\n  return value + 1;\n}\n",
        encoding="utf-8",
    )
    (repo / "README.md").write_text(
        f"# {name}\n\nA small demo repository used by the Phase 2 tests.\n",
        encoding="utf-8",
    )
    (repo / "requirements.txt").write_text(
        "flask==3.0.0\nrequests>=2.0\n", encoding="utf-8"
    )
    (repo / ".git").mkdir()
    (repo / ".git" / "config").write_text("secret git config", encoding="utf-8")
    (repo / "node_modules").mkdir()
    (repo / "node_modules" / "junk.js").write_text(
        "console.log('dependency noise');", encoding="utf-8"
    )
    (repo / ".env").write_text("API_TOKEN=super-secret", encoding="utf-8")
    (repo / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00binary")
    return repo


# ---------------------------------------------------------------------------
# URL validation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "url,expected",
    [
        ("https://github.com/octocat/Hello-World", "github:octocat/hello-world"),
        ("https://github.com/octocat/Hello-World.git", "github:octocat/hello-world"),
        ("https://www.github.com/octocat/Hello-World", "github:octocat/hello-world"),
        ("https://github.com/owner-name/repo_name", "github:owner-name/repo_name"),
        ("  https://GITHUB.com/Owner/Repo  ", "github:owner/repo"),
    ],
)
def test_validate_accepts_public_github_urls(url: str, expected: str) -> None:
    location = validate_github_url(url)
    assert location.repo_id == expected
    assert location.canonical_url.startswith("https://github.com/")
    assert location.full_name.count("/") == 1


@pytest.mark.parametrize(
    "url",
    [
        "",
        "   ",
        "http://github.com/owner/repo",
        "git://github.com/owner/repo",
        "ssh://github.com/owner/repo",
        "git@github.com:owner/repo.git",
        "https://gitlab.com/owner/repo",
        "https://example.com/owner/repo",
        "https://github.com/owner",
        "https://github.com/owner/repo/tree/main",
        "https://github.com/owner/repo?tab=readme",
        "https://github.com/owner/repo#readme",
        "https://user:pass@github.com/owner/repo",
        "https://github.com:8080/owner/repo",
        "https://github.com/-bad/repo",
        "https://github.com/owner/-repo",
        "https://github.com/../repo",
        "https://github.com/owner/repo\nrm -rf /",
        "https://github.com/" + ("a" * 400) + "/repo",
    ],
)
def test_validate_rejects_bad_urls(url: str) -> None:
    with pytest.raises(RepositoryValidationError):
        validate_github_url(url)


@pytest.mark.parametrize("value", [None, 123, ["https://github.com/a/b"]])
def test_validate_rejects_non_text(value) -> None:
    with pytest.raises(RepositoryValidationError):
        validate_github_url(value)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Local folder import and indexing
# ---------------------------------------------------------------------------


def test_folder_import_indexes_and_persists(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    manager = make_manager(tmp_path)
    record = manager.import_folder(str(repo))

    assert record.source_type == "folder"
    assert record.file_count == 4  # app.py, utils.js, README.md, requirements.txt
    assert record.chunk_count == 4
    assert record.languages["python"] == 1
    assert record.languages["javascript"] == 1
    assert record.readme_path == "README.md"
    assert "demo repository" in (record.description or "").lower()

    # Excluded folders/files and binaries are not indexed.
    paths = {row["path"] for row in manager.store.files(record.repo_id)}
    assert paths == {"src/app.py", "src/utils.js", "README.md", "requirements.txt"}
    assert not any(path.startswith(".git/") for path in paths)
    assert not any(path.startswith("node_modules/") for path in paths)
    assert ".env" not in paths
    assert "logo.png" not in paths

    # Symbols and dependencies are extracted and stored.
    symbols = manager.store.symbols(record.repo_id)
    assert {row["name"] for row in symbols} >= {"Greeter", "greet", "main", "helper"}
    dependencies = manager.store.dependencies(record.repo_id)
    assert {row["name"] for row in dependencies} == {"flask", "requests"}

    # A fresh manager over the same SQLite file sees the same repository.
    reopened = RepositoryManager(
        db_path=tmp_path / "phase2-test.db", work_dir=tmp_path / "work2"
    )
    persisted = reopened.get_repository(record.repo_id)
    assert persisted is not None
    assert persisted.file_count == record.file_count
    assert reopened.dynamic_facts(record.repo_id)


def test_folder_import_is_deterministic_and_does_not_modify_source(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    before = sorted(path.relative_to(repo).as_posix() for path in repo.rglob("*"))
    manager = make_manager(tmp_path)
    manager.import_folder(str(repo))
    after = sorted(path.relative_to(repo).as_posix() for path in repo.rglob("*"))
    assert before == after


def test_duplicate_folder_import_is_rejected(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    manager = make_manager(tmp_path)
    first = manager.import_folder(str(repo))
    with pytest.raises(DuplicateRepositoryError):
        manager.import_folder(str(repo))
    with pytest.raises(DuplicateRepositoryError):
        manager.import_folder(str(Path(str(repo) + "/")))
    assert manager.get_repository(first.repo_id) is not None


def test_import_rejects_missing_or_invalid_local_paths(tmp_path: Path) -> None:
    manager = make_manager(tmp_path)
    with pytest.raises(RepositoryValidationError):
        manager.import_folder(str(tmp_path / "missing"))
    with pytest.raises(RepositoryValidationError):
        manager.import_zip(str(tmp_path / "missing.zip"))
    file_path = tmp_path / "not-a-folder.txt"
    file_path.write_text("hello", encoding="utf-8")
    with pytest.raises(RepositoryValidationError):
        manager.import_folder(str(file_path))


def test_import_limit_is_enforced(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    manager = make_manager(tmp_path, max_repo_files=2)
    with pytest.raises(RepositoryLimitError):
        manager.import_folder(str(repo))


def test_secret_content_is_withheld_from_index(tmp_path: Path) -> None:
    repo = tmp_path / "secret-repo"
    repo.mkdir()
    (repo / "config.py").write_text(
        'API_KEY = "sk-abcdefghijklmnopqrstuvwxyz012345"\n', encoding="utf-8"
    )
    (repo / "safe.py").write_text("VALUE = 1\n", encoding="utf-8")
    manager = make_manager(tmp_path)
    record = manager.import_folder(str(repo))

    rows = {row["path"]: row for row in manager.store.files(record.repo_id)}
    assert rows["config.py"]["is_secret"] == 1
    assert rows["config.py"]["content"] == ""
    assert rows["safe.py"]["content"] != ""

    answer = manager.explain_file(record.repo_id, "config.py")
    assert "withheld" in answer.text.lower()


# ---------------------------------------------------------------------------
# ZIP import
# ---------------------------------------------------------------------------


def make_zip(tmp_path: Path, entries: dict) -> Path:
    archive = tmp_path / "example.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        for name, content in entries.items():
            bundle.writestr(name, content)
    return archive


def test_zip_import_collapses_single_top_directory(tmp_path: Path) -> None:
    archive = make_zip(
        tmp_path,
        {
            "project/README.md": "# Zipped\n\nA zipped demo project for tests.\n",
            "project/src/main.py": "def main():\n    return 1\n",
        },
    )
    manager = make_manager(tmp_path)
    record = manager.import_zip(str(archive))
    assert record.source_type == "zip"
    assert {row["path"] for row in manager.store.files(record.repo_id)} == {
        "README.md",
        "src/main.py",
    }
    assert manager.find_symbols(record.repo_id, "main", "function").status == "answered"


def test_zip_path_traversal_is_rejected(tmp_path: Path) -> None:
    archive = make_zip(tmp_path, {"../evil.py": "print('bad')"})
    manager = make_manager(tmp_path)
    with pytest.raises(RepositoryValidationError):
        manager.import_zip(str(archive))


def test_zip_absolute_path_is_rejected(tmp_path: Path) -> None:
    archive = make_zip(tmp_path, {"/absolute.py": "print('bad')"})
    manager = make_manager(tmp_path)
    with pytest.raises(RepositoryValidationError):
        manager.import_zip(str(archive))


def test_invalid_zip_is_rejected(tmp_path: Path) -> None:
    bogus = tmp_path / "bogus.zip"
    bogus.write_bytes(b"not a zip file")
    manager = make_manager(tmp_path)
    with pytest.raises(RepositoryValidationError):
        manager.import_zip(str(bogus))


def test_zip_file_count_limit_is_enforced(tmp_path: Path) -> None:
    archive = make_zip(
        tmp_path,
        {f"file{i}.txt": "data" for i in range(5)},
    )
    manager = make_manager(tmp_path, max_zip_files=2)
    with pytest.raises(RepositoryLimitError):
        manager.import_zip(str(archive))


# ---------------------------------------------------------------------------
# Multiple repositories and fact isolation
# ---------------------------------------------------------------------------


def test_multiple_repositories_are_isolated(tmp_path: Path) -> None:
    first = make_repo(tmp_path, "alpha")
    second = make_repo(tmp_path, "beta")
    (second / "src" / "model.py").write_text(
        "class BetaModel:\n    pass\n", encoding="utf-8"
    )

    manager = make_manager(tmp_path)
    alpha = manager.import_folder(str(first))
    beta = manager.import_folder(str(second))
    assert alpha.repo_id != beta.repo_id
    assert {record.repo_id for record in manager.list_repositories()} == {
        alpha.repo_id,
        beta.repo_id,
    }

    alpha_facts = manager.dynamic_facts(alpha.repo_id)
    beta_facts = manager.dynamic_facts(beta.repo_id)
    assert alpha_facts and beta_facts
    assert all(fact.atom.args[0] == alpha.repo_id for fact in alpha_facts)
    assert all(fact.atom.args[0] == beta.repo_id for fact in beta_facts)

    # Querying one repository never leaks another repository's file names.
    alpha_structure = manager.structure(alpha.repo_id).text
    beta_structure = manager.structure(beta.repo_id).text
    assert "BetaModel" not in alpha_structure
    assert "model.py" in beta_structure
    assert "model.py" not in alpha_structure

    # Deleting one repository leaves the other intact.
    assert manager.delete_repository(beta.repo_id) is True
    assert manager.get_repository(alpha.repo_id) is not None
    assert manager.get_repository(beta.repo_id) is None


def test_dynamic_facts_do_not_modify_frozen_knowledge(tmp_path: Path) -> None:
    static = KnowledgeBase.from_directory(KNOWLEDGE_DIR)
    static_fact_ids = {fact.id for fact in static.facts}
    static_repos = set(static.repositories())
    assert len(static.facts) == 84
    assert len(static.rules) == 18

    manager = make_manager(tmp_path)
    record = manager.import_folder(str(make_repo(tmp_path)))
    dynamic = manager.knowledge_base(record.repo_id)

    assert all(fact.id not in static_fact_ids for fact in dynamic.facts)
    assert set(static.repositories()) == static_repos
    assert record.repo_id not in static.repositories()


def test_dynamic_rules_prove_repository_languages(tmp_path: Path) -> None:
    manager = make_manager(tmp_path)
    record = manager.import_folder(str(make_repo(tmp_path)))
    kb = manager.knowledge_base(record.repo_id)

    python = backward_chain(Atom("repo_is_python", (record.repo_id,)), kb.facts, kb.rules)
    documented = backward_chain(
        Atom("repo_is_documented", (record.repo_id,)), kb.facts, kb.rules
    )
    assert python.status == "proved"
    assert "R17" in python.rules_fired
    assert documented.status == "proved"
    assert "R18" in documented.rules_fired


# ---------------------------------------------------------------------------
# Evidence-based query handlers
# ---------------------------------------------------------------------------


def test_structure_directory_files_symbols_and_dependencies(tmp_path: Path) -> None:
    manager = make_manager(tmp_path)
    record = manager.import_folder(str(make_repo(tmp_path)))

    structure = manager.structure(record.repo_id)
    assert structure.status == "answered"
    assert "src/" in structure.text
    assert "app.py" in structure.text

    listing = manager.list_directory(record.repo_id, "src")
    assert listing.status == "answered"
    assert "app.py" in listing.text
    assert "utils.js" in listing.text

    missing_dir = manager.list_directory(record.repo_id, "does-not-exist")
    assert missing_dir.status == "missing"

    files = manager.find_files(record.repo_id, "*.py")
    assert files.status == "answered"
    assert "src/app.py" in files.text
    assert "utils.js" not in files.text

    explained = manager.explain_file(record.repo_id, "src/app.py")
    assert explained.status == "answered"
    assert "Greeter" in explained.text
    assert "Purpose evidence" in explained.text

    symbols = manager.find_symbols(record.repo_id, "Greeter", "class")
    assert symbols.status == "answered"
    assert "Greeter" in symbols.text

    architecture = manager.architecture(record.repo_id)
    assert architecture.status == "answered"
    assert "Architecture summary" in architecture.text
    assert "Languages:" in architecture.text

    dependencies = manager.dependencies(record.repo_id)
    assert dependencies.status == "answered"
    assert "flask" in dependencies.text
    assert "requests" in dependencies.text


def test_missing_evidence_is_not_guessed(tmp_path: Path) -> None:
    repo = tmp_path / "plain"
    repo.mkdir()
    (repo / "notes.txt").write_text("just some notes\n", encoding="utf-8")
    manager = make_manager(tmp_path)
    record = manager.import_folder(str(repo))

    dependencies = manager.dependencies(record.repo_id)
    assert dependencies.status == "missing"
    assert "will not guess" in dependencies.text.lower()
    assert manager.find_symbols(record.repo_id, "nope", "").status == "missing"


# ---------------------------------------------------------------------------
# Dialogue integration
# ---------------------------------------------------------------------------


def test_dialogue_answers_imported_repository(tmp_path: Path) -> None:
    manager = make_manager(tmp_path)
    record = manager.import_folder(str(make_repo(tmp_path)))
    kb = KnowledgeBase.from_directory(KNOWLEDGE_DIR)
    recognizer = IntentRecognizer(KNOWLEDGE_DIR / "intents.json")
    dialogue = DialogueManager(kb, recognizer, manager)

    listing = dialogue.handle("s1", "list repositories")
    assert listing["status"] == "answered"
    assert record.full_name in listing["answer"]

    count = dialogue.handle("s1", f"how many files does {record.full_name} have")
    assert count["status"] == "answered"
    assert str(record.file_count) in count["answer"]
    assert count["facts_used"]

    structure = dialogue.handle("s1", f"show the structure of {record.full_name}")
    assert structure["status"] == "answered"
    assert "app.py" in structure["answer"]

    explain = dialogue.handle(
        "s1", f"explain file src/app.py in {record.full_name}"
    )
    assert explain["status"] == "answered"
    assert "Greeter" in explain["answer"]

    proof = dialogue.handle(
        "s1", f"is {record.full_name} written in python"
    )
    assert proof["answer"].startswith("YES")
    assert "R17" in proof["rules_fired"]

    why = dialogue.handle("s1", "why")
    assert why["status"] == "explained"


def test_dialogue_follow_up_can_resolve_imported_repository(tmp_path: Path) -> None:
    manager = make_manager(tmp_path)
    record = manager.import_folder(str(make_repo(tmp_path)))
    kb = KnowledgeBase.from_directory(KNOWLEDGE_DIR)
    recognizer = IntentRecognizer(KNOWLEDGE_DIR / "intents.json")
    dialogue = DialogueManager(kb, recognizer, manager)

    first = dialogue.handle("s1", "show the structure")
    assert first["status"] == "follow_up"
    second = dialogue.handle("s1", record.full_name)
    assert second["status"] == "answered"
    assert "app.py" in second["answer"]


def test_detailed_queries_reject_static_only_repositories() -> None:
    kb = KnowledgeBase.from_directory(KNOWLEDGE_DIR)
    recognizer = IntentRecognizer(KNOWLEDGE_DIR / "intents.json")
    # No dynamic manager: the frozen snapshot has counts, not file content.
    dialogue = DialogueManager(kb, recognizer)
    result = dialogue.handle(
        "s1", "show the structure of aj005px/Movie-Recommender"
    )
    assert result["status"] == "missing"
    assert "Import" in result["answer"]


# ---------------------------------------------------------------------------
# Import job manager (used by the HTTP UI)
# ---------------------------------------------------------------------------


def test_import_job_rejects_obvious_errors_synchronously(tmp_path: Path) -> None:
    manager = make_manager(tmp_path)
    jobs = ImportJobManager(manager)
    with pytest.raises(RepositoryValidationError):
        jobs.submit("url", "http://example.com/owner/repo")
    with pytest.raises(RepositoryValidationError):
        jobs.submit("folder", str(tmp_path / "missing"))
    with pytest.raises(RepositoryValidationError):
        jobs.submit("unknown", "x")


def test_import_job_succeeds_in_background(tmp_path: Path) -> None:
    manager = make_manager(tmp_path)
    repo = make_repo(tmp_path)
    jobs = ImportJobManager(manager)
    job = jobs.submit("folder", str(repo))

    deadline = time.time() + 10
    payload = None
    while time.time() < deadline:
        payload = jobs.get(job.id)
        assert payload is not None
        if payload["status"] in {"succeeded", "failed"}:
            break
        time.sleep(0.02)

    assert payload is not None
    assert payload["status"] == "succeeded", payload
    assert payload["progress"] == 100
    assert payload["repository"]["file_count"] == 4
    assert manager.get_repository(payload["repo_id"]) is not None
