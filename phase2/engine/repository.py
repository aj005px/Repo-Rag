"""Dynamic repository import, local indexing and evidence-based queries.

This module adds a second, *additive* knowledge source to Phase 2. The frozen
84 facts and 18 rules in ``phase2/knowledge/`` are never edited. Imported
repositories get their own SQLite rows and their own dynamic facts, keyed by a
repository identity such as ``github:owner/repo``.

Design rules
------------
- GitHub URLs are downloaded with the **Git CLI**, never the GitHub REST or
  GraphQL API, and never with a token.
- ``subprocess`` always receives an argument list and ``shell=False``.
- Local folders and ZIP archives can be imported without any network access.
- After indexing, every query reads only the local SQLite database, so queries
  keep working offline even if the clone/folder/ZIP is deleted.
- The indexer excludes dependency trees, build output, caches, binaries and
  credential-like files.

Only the Python standard library is used.
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import uuid
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.parse import urlsplit

from phase2.config import (
    DATABASE_PATH,
    GIT_CLONE_TIMEOUT_SECONDS,
    IMPORT_WORK_DIR,
    KNOWLEDGE_DIR,
    MAX_DEPENDENCIES,
    MAX_FILE_BYTES,
    MAX_INDEXED_FILES,
    MAX_REPO_BYTES,
    MAX_REPO_FILES,
    MAX_SYMBOLS,
    MAX_TOTAL_INDEXED_BYTES,
    MAX_ZIP_BYTES,
    MAX_ZIP_FILES,
)
from phase2.engine.kb import KnowledgeBase
from phase2.engine.terms import Atom, Fact

# ---------------------------------------------------------------------------
# Validation and identities
# ---------------------------------------------------------------------------

GITHUB_HOSTS = {"github.com", "www.github.com"}
OWNER_RE = re.compile(r"^(?!-)[A-Za-z0-9-]{1,39}(?<!-)$")
REPO_RE = re.compile(r"^[A-Za-z0-9._-]{1,100}$")

MAX_URL_LENGTH = 300


class RepositoryError(RuntimeError):
    """Base class for repository import failures."""


class RepositoryValidationError(RepositoryError):
    """The URL or local source is malformed or unsupported."""


class RepositoryImportError(RepositoryError):
    """Cloning, extracting, indexing or persistence failed."""


class RepositoryLimitError(RepositoryImportError):
    """A configured size or file-count limit was exceeded."""


class DuplicateRepositoryError(RepositoryImportError):
    """The same repository/source is already imported."""


@dataclass(frozen=True)
class GitHubLocation:
    owner: str
    repo: str
    repo_id: str
    canonical_url: str
    full_name: str


def validate_github_url(url: str) -> GitHubLocation:
    """Validate a public GitHub HTTPS URL and return its canonical identity.

    Only ``https://github.com/<owner>/<repo>`` (optionally ending in ``.git``)
    is accepted. Credentials, ports, query strings, fragments, extra path
    segments and every non-GitHub host are rejected. The function performs no
    network access, so it is safe to call before cloning.
    """

    if not isinstance(url, str):
        raise RepositoryValidationError("Repository URL must be text.")
    raw = url.strip()
    if not raw:
        raise RepositoryValidationError("Repository URL is empty.")
    if len(raw) > MAX_URL_LENGTH:
        raise RepositoryValidationError("Repository URL is too long.")
    if any(character in raw for character in ("\n", "\r", "\x00")):
        raise RepositoryValidationError("Repository URL contains control characters.")

    try:
        parsed = urlsplit(raw)
        port = parsed.port
    except ValueError as exc:
        raise RepositoryValidationError("Repository URL is malformed.") from exc

    if parsed.scheme.lower() != "https":
        raise RepositoryValidationError("Only HTTPS GitHub URLs are accepted.")
    host = (parsed.hostname or "").lower()
    if host not in GITHUB_HOSTS:
        raise RepositoryValidationError(
            "Unsupported host. Use a public https://github.com/owner/repo URL."
        )
    if parsed.username or parsed.password:
        raise RepositoryValidationError("GitHub URLs must not contain credentials.")
    if port not in (None, 443):
        raise RepositoryValidationError("GitHub URLs must not contain a custom port.")
    if parsed.query or parsed.fragment:
        raise RepositoryValidationError(
            "GitHub URLs must not contain a query string or fragment."
        )

    path = parsed.path or ""
    segments = [segment for segment in path.split("/") if segment]
    if len(segments) != 2:
        raise RepositoryValidationError(
            "GitHub URL must point to a repository: https://github.com/owner/repo"
        )
    owner, repo = segments
    if repo.lower().endswith(".git"):
        repo = repo[:-4]
    if not owner or not repo:
        raise RepositoryValidationError("GitHub URL is missing an owner or repository name.")
    if owner in {".", ".."} or repo in {".", ".."}:
        raise RepositoryValidationError("GitHub URL contains an unsafe path segment.")
    if not OWNER_RE.match(owner):
        raise RepositoryValidationError("Invalid GitHub owner name.")
    if not REPO_RE.match(repo) or repo.startswith("-"):
        raise RepositoryValidationError("Invalid GitHub repository name.")

    full_name = f"{owner}/{repo}"
    return GitHubLocation(
        owner=owner,
        repo=repo,
        repo_id=f"github:{owner.lower()}/{repo.lower()}",
        canonical_url=f"https://github.com/{full_name}",
        full_name=full_name,
    )


def normalize_source_path(source: str) -> Path:
    """Expand and resolve a local folder/ZIP path without touching the file."""

    if not isinstance(source, str) or not source.strip():
        raise RepositoryValidationError("Local path is empty.")
    try:
        path = Path(source.strip()).expanduser().resolve()
    except (OSError, RuntimeError) as exc:
        raise RepositoryValidationError("Local path could not be resolved.") from exc
    if not path.exists():
        raise RepositoryValidationError(f"Local path does not exist: {path}")
    return path


# ---------------------------------------------------------------------------
# Indexing rules
# ---------------------------------------------------------------------------

EXCLUDED_DIRS = {
    ".git",
    ".hg",
    ".svn",
    "node_modules",
    "bower_components",
    "vendor",
    "venv",
    ".venv",
    "env",
    ".env",
    "virtualenv",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".cache",
    "build",
    "dist",
    "out",
    "target",
    "bin",
    "obj",
    ".next",
    ".nuxt",
    ".svelte-kit",
    "coverage",
    "htmlcov",
    "site-packages",
    ".tox",
    ".nox",
    ".eggs",
    ".idea",
    ".vscode",
    ".gradle",
    ".mvn",
    "pods",
    "deriveddata",
    ".terraform",
    ".serverless",
}

EXCLUDED_FILE_PATTERNS = (
    ".env",
    ".env.*",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "*.jks",
    "*.keystore",
    "*.ppk",
    "id_rsa",
    "id_dsa",
    "id_ecdsa",
    "id_ed25519",
    ".netrc",
    ".npmrc",
    ".pypirc",
    ".htpasswd",
    "credentials.json",
    "credentials.yaml",
    "credentials.yml",
    "secrets.json",
    "secrets.yaml",
    "secrets.yml",
    "auth.json",
    "token.json",
    "tokens.json",
    "service-account*.json",
    "*.kdbx",
    "*.crt",
    "*.cer",
    "*.der",
    "*.sqlite",
    "*.sqlite3",
    "*.db",
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "poetry.lock",
    "pipfile.lock",
    "cargo.lock",
    "gemfile.lock",
    "composer.lock",
    "*.min.js",
    "*.min.css",
    "*.map",
)

BINARY_EXTENSIONS = {
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".bmp",
    ".ico",
    ".webp",
    ".tif",
    ".tiff",
    ".svg",
    ".pdf",
    ".zip",
    ".tar",
    ".gz",
    ".tgz",
    ".bz2",
    ".xz",
    ".7z",
    ".rar",
    ".jar",
    ".war",
    ".ear",
    ".class",
    ".pyc",
    ".pyo",
    ".so",
    ".dylib",
    ".dll",
    ".exe",
    ".msi",
    ".o",
    ".obj",
    ".a",
    ".lib",
    ".bin",
    ".dat",
    ".db",
    ".sqlite",
    ".sqlite3",
    ".woff",
    ".woff2",
    ".ttf",
    ".otf",
    ".eot",
    ".mp3",
    ".mp4",
    ".mov",
    ".avi",
    ".mkv",
    ".wav",
    ".flac",
    ".ogg",
    ".webm",
    ".ipynb",
    ".pkl",
    ".pickle",
    ".npy",
    ".npz",
    ".h5",
    ".hdf5",
    ".parquet",
    ".feather",
    ".onnx",
    ".pt",
    ".pth",
    ".ckpt",
    ".model",
    ".weights",
    ".csv",
    ".tsv",
    ".xls",
    ".xlsx",
    ".doc",
    ".docx",
    ".ppt",
    ".pptx",
}

LANGUAGE_BY_EXTENSION = {
    ".py": "python",
    ".pyi": "python",
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".java": "java",
    ".kt": "kotlin",
    ".kts": "kotlin",
    ".go": "go",
    ".rs": "rust",
    ".rb": "ruby",
    ".php": "php",
    ".c": "c",
    ".h": "c",
    ".cc": "c++",
    ".cpp": "c++",
    ".cxx": "c++",
    ".hpp": "c++",
    ".hh": "c++",
    ".cs": "csharp",
    ".swift": "swift",
    ".m": "objective-c",
    ".mm": "objective-c",
    ".scala": "scala",
    ".sh": "shell",
    ".bash": "shell",
    ".zsh": "shell",
    ".fish": "shell",
    ".ps1": "powershell",
    ".sql": "sql",
    ".html": "html",
    ".htm": "html",
    ".css": "css",
    ".scss": "scss",
    ".sass": "sass",
    ".less": "less",
    ".vue": "vue",
    ".svelte": "svelte",
    ".json": "json",
    ".json5": "json",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".toml": "toml",
    ".xml": "xml",
    ".md": "markdown",
    ".markdown": "markdown",
    ".rst": "rst",
    ".txt": "text",
    ".ini": "ini",
    ".cfg": "ini",
    ".conf": "ini",
    ".gradle": "groovy",
    ".groovy": "groovy",
    ".lua": "lua",
    ".pl": "perl",
    ".pm": "perl",
    ".r": "r",
    ".dart": "dart",
    ".ex": "elixir",
    ".exs": "elixir",
    ".erl": "erlang",
    ".hrl": "erlang",
    ".fs": "fsharp",
    ".fsx": "fsharp",
    ".clj": "clojure",
    ".cljs": "clojure",
    ".hs": "haskell",
    ".sol": "solidity",
    ".proto": "protobuf",
    ".graphql": "graphql",
    ".gql": "graphql",
    ".dockerfile": "dockerfile",
    ".cmake": "cmake",
    ".mk": "makefile",
}

SPECIAL_LANGUAGE_NAMES = {
    "dockerfile": "dockerfile",
    "makefile": "makefile",
    "cmakelists.txt": "cmake",
    "jenkinsfile": "groovy",
    "gemfile": "ruby",
    "rakefile": "ruby",
    "pipfile": "toml",
    "procfile": "text",
    "license": "text",
    "readme": "markdown",
}

README_NAMES = {
    "readme",
    "readme.md",
    "readme.markdown",
    "readme.rst",
    "readme.txt",
}

MANIFEST_NAMES = {
    "requirements.txt",
    "pyproject.toml",
    "package.json",
    "cargo.toml",
    "go.mod",
    "gemfile",
    "composer.json",
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "environment.yml",
    "environment.yaml",
    "pipfile",
}

ENTRY_POINT_NAMES = {
    "main.py",
    "app.py",
    "__main__.py",
    "manage.py",
    "server.py",
    "wsgi.py",
    "asgi.py",
    "index.js",
    "index.ts",
    "main.js",
    "main.ts",
    "main.tsx",
    "app.js",
    "app.tsx",
    "server.js",
    "server.ts",
    "main.go",
    "main.rs",
    "main.c",
    "main.cpp",
    "main.cs",
    "program.cs",
    "application.java",
    "mod.rs",
    "lib.rs",
}

SECRET_CONTENT_PATTERNS = (
    re.compile(r"-----BEGIN (?:RSA |DSA |EC |OPENSSH )?PRIVATE KEY-----"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"),
    re.compile(
        r"(?i)\b(?:password|passwd|api[_-]?key|secret[_-]?key)\s*[:=]\s*['\"][^'\"]{8,}['\"]"
    ),
)

SYMBOL_PATTERNS: Tuple[Tuple[str, re.Pattern], ...] = (
    ("class", re.compile(r"^\s*class\s+([A-Za-z_]\w*)\s*(?:[\(:]|$)", re.MULTILINE)),
    (
        "function",
        re.compile(r"^\s*(?:async\s+)?def\s+([A-Za-z_]\w*)\s*\(", re.MULTILINE),
    ),
    (
        "class",
        re.compile(
            r"^\s*(?:export\s+)?(?:default\s+)?(?:abstract\s+)?class\s+([A-Za-z_$][\w$]*)",
            re.MULTILINE,
        ),
    ),
    (
        "function",
        re.compile(
            r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s+([A-Za-z_$][\w$]*)",
            re.MULTILINE,
        ),
    ),
    (
        "function",
        re.compile(
            r"^\s*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?(?:\([^)]*\)|[A-Za-z_$][\w$]*)\s*=>",
            re.MULTILINE,
        ),
    ),
    (
        "interface",
        re.compile(r"^\s*(?:export\s+)?interface\s+([A-Za-z_$][\w$]*)", re.MULTILINE),
    ),
    (
        "type",
        re.compile(r"^\s*(?:export\s+)?type\s+([A-Za-z_$][\w$]*)\s*=", re.MULTILINE),
    ),
    (
        "function",
        re.compile(r"^\s*func\s+(?:\([^)]*\)\s*)?([A-Za-z_]\w*)", re.MULTILINE),
    ),
    (
        "type",
        re.compile(r"^\s*type\s+([A-Za-z_]\w*)\s+(?:struct|interface)", re.MULTILINE),
    ),
    (
        "function",
        re.compile(r"^\s*(?:pub\s+)?(?:async\s+)?fn\s+([A-Za-z_]\w*)", re.MULTILINE),
    ),
    (
        "type",
        re.compile(r"^\s*(?:pub\s+)?(?:struct|enum|trait)\s+([A-Za-z_]\w*)", re.MULTILINE),
    ),
    ("function", re.compile(r"^\s*def\s+([A-Za-z_]\w*[!?=]?)", re.MULTILINE)),
    (
        "class",
        re.compile(
            r"^\s*(?:public\s+|private\s+|protected\s+)?(?:abstract\s+|final\s+)?"
            r"(?:class|interface|enum|record)\s+([A-Za-z_]\w*)",
            re.MULTILINE,
        ),
    ),
)


@dataclass
class RepositoryLimits:
    """Bounded import limits. Tests can use smaller values."""

    clone_timeout: int = GIT_CLONE_TIMEOUT_SECONDS
    max_repo_files: int = MAX_REPO_FILES
    max_repo_bytes: int = MAX_REPO_BYTES
    max_indexed_files: int = MAX_INDEXED_FILES
    max_total_indexed_bytes: int = MAX_TOTAL_INDEXED_BYTES
    max_file_bytes: int = MAX_FILE_BYTES
    max_symbols: int = MAX_SYMBOLS
    max_dependencies: int = MAX_DEPENDENCIES
    max_zip_files: int = MAX_ZIP_FILES
    max_zip_bytes: int = MAX_ZIP_BYTES


@dataclass
class IndexedFile:
    path: str
    language: str
    size: int
    line_count: int
    content: str
    content_hash: str
    is_secret: bool = False


@dataclass
class IndexedSymbol:
    file_path: str
    kind: str
    name: str
    line: int
    signature: str


@dataclass
class IndexedDependency:
    ecosystem: str
    name: str
    spec: str
    source_file: str


@dataclass
class IndexResult:
    files: List[IndexedFile] = field(default_factory=list)
    symbols: List[IndexedSymbol] = field(default_factory=list)
    dependencies: List[IndexedDependency] = field(default_factory=list)
    languages: Dict[str, int] = field(default_factory=dict)
    total_bytes: int = 0
    readme_path: Optional[str] = None
    description: Optional[str] = None
    entry_points: List[str] = field(default_factory=list)
    truncated: bool = False
    skipped_binary: int = 0
    skipped_secret: int = 0

    @property
    def file_count(self) -> int:
        return len(self.files)

    @property
    def content_file_count(self) -> int:
        return sum(1 for item in self.files if item.content)

    @property
    def chunk_count(self) -> int:
        # One content-bearing file is one local chunk. This keeps the dynamic
        # index small and deterministic while still matching the Phase 1
        # ``repo_chunk_count`` vocabulary.
        return self.content_file_count

    @property
    def symbol_count(self) -> int:
        return len(self.symbols)


@dataclass
class RepositoryRecord:
    repo_id: str
    source_type: str
    source_url: str
    owner: str
    name: str
    full_name: str
    description: Optional[str]
    readme_path: Optional[str]
    imported_at: str
    file_count: int
    content_file_count: int
    chunk_count: int
    symbol_count: int
    total_bytes: int
    languages: Dict[str, int]
    truncated: bool
    status: str = "ready"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "repo_id": self.repo_id,
            "source_type": self.source_type,
            "source_url": self.source_url,
            "owner": self.owner,
            "name": self.name,
            "full_name": self.full_name,
            "description": self.description,
            "readme_path": self.readme_path,
            "imported_at": self.imported_at,
            "file_count": self.file_count,
            "content_file_count": self.content_file_count,
            "chunk_count": self.chunk_count,
            "symbol_count": self.symbol_count,
            "total_bytes": self.total_bytes,
            "languages": dict(self.languages),
            "truncated": self.truncated,
            "status": self.status,
        }


@dataclass
class QueryAnswer:
    status: str
    text: str
    facts: List[Fact] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Indexer
# ---------------------------------------------------------------------------


def detect_language(path: str) -> str:
    name = PurePosixPath(path).name.lower()
    if name in SPECIAL_LANGUAGE_NAMES:
        return SPECIAL_LANGUAGE_NAMES[name]
    suffix = PurePosixPath(path).suffix.lower()
    if suffix in LANGUAGE_BY_EXTENSION:
        return LANGUAGE_BY_EXTENSION[suffix]
    if not suffix:
        return "text"
    return "text"


def _is_excluded_dir(name: str) -> bool:
    return name.lower() in EXCLUDED_DIRS


def _is_excluded_file(relative_path: str) -> bool:
    name = PurePosixPath(relative_path).name.lower()
    if name in {".ds_store", "thumbs.db"}:
        return True
    if name in EXCLUDED_FILE_PATTERNS:
        return True
    return any(fnmatch.fnmatch(name, pattern) for pattern in EXCLUDED_FILE_PATTERNS)


def _is_binary_extension(relative_path: str) -> bool:
    return PurePosixPath(relative_path).suffix.lower() in BINARY_EXTENSIONS


def _contains_secret_content(text: str) -> bool:
    return any(pattern.search(text) for pattern in SECRET_CONTENT_PATTERNS)


def _looks_binary(data: bytes) -> bool:
    if b"\x00" in data[:8192]:
        return True
    return False


def _extract_readme_description(text: str) -> Optional[str]:
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith(("<!--", "[![", "![", "<img", "<p", "<div", "---", "===", "```")):
            continue
        if line.startswith("#"):
            continue
        if line.lower().startswith(("badge", "build status", "table of contents")):
            continue
        line = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", line)
        line = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", line)
        line = re.sub(r"[*_`>#]+", "", line).strip()
        if len(line) >= 12:
            return line[:300]
    return None


def _extract_symbols(path: str, text: str, limit: int) -> List[IndexedSymbol]:
    language = detect_language(path)
    if language in {"markdown", "text", "json", "yaml", "toml", "xml", "text"}:
        return []
    found: List[IndexedSymbol] = []
    seen = set()
    lines = text.splitlines()
    for kind, pattern in SYMBOL_PATTERNS:
        for match in pattern.finditer(text):
            name = match.group(1)
            if not name or name.lower() in {
                "if",
                "for",
                "while",
                "switch",
                "catch",
                "return",
                "new",
            }:
                continue
            line_number = text.count("\n", 0, match.start()) + 1
            key = (kind, name, line_number)
            if key in seen:
                continue
            seen.add(key)
            signature = lines[line_number - 1].strip()[:160] if line_number - 1 < len(lines) else ""
            found.append(
                IndexedSymbol(
                    file_path=path,
                    kind=kind,
                    name=name,
                    line=line_number,
                    signature=signature,
                )
            )
            if len(found) >= limit:
                return found
    found.sort(key=lambda item: (item.line, item.kind, item.name))
    return found


def _split_requirement(raw: str) -> Optional[Tuple[str, str]]:
    line = raw.strip()
    if not line or line.startswith("#"):
        return None
    line = line.split("#", 1)[0].strip()
    if not line or line.startswith(("-", "git+", "http://", "https://", "file:")):
        return None
    line = line.split(";", 1)[0].strip()
    match = re.match(r"^([A-Za-z0-9_.-]+)(?:\[[^\]]+\])?\s*(.*)$", line)
    if not match:
        return None
    name = match.group(1)
    spec = match.group(2).strip() or "*"
    return name, spec


def _parse_dependencies(relative_path: str, text: str) -> List[IndexedDependency]:
    name = PurePosixPath(relative_path).name.lower()
    dependencies: List[IndexedDependency] = []

    def add(ecosystem: str, package: str, spec: str = "*") -> None:
        package = package.strip()
        if package:
            dependencies.append(
                IndexedDependency(
                    ecosystem=ecosystem,
                    name=package,
                    spec=(spec or "*").strip(),
                    source_file=relative_path,
                )
            )

    if name.startswith("requirements") and name.endswith(".txt"):
        for line in text.splitlines():
            parsed = _split_requirement(line)
            if parsed:
                add("pypi", parsed[0], parsed[1])
        return dependencies

    if name == "pyproject.toml":
        blocks = re.findall(
            r"(?ms)^\s*(?:dependencies|[\w-]+\s*=\s*)\s*=\s*\[(.*?)\]",
            text,
        )
        for block in blocks:
            for item in re.findall(r"['\"]([^'\"]+)['\"]", block):
                parsed = _split_requirement(item)
                if parsed:
                    add("pypi", parsed[0], parsed[1])
        return dependencies

    if name == "package.json":
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return dependencies
        for section in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
            values = data.get(section)
            if isinstance(values, dict):
                for package, spec in values.items():
                    add("npm", str(package), str(spec))
        return dependencies

    if name == "cargo.toml":
        section = ""
        for raw in text.splitlines():
            line = raw.strip()
            if line.startswith("[") and line.endswith("]"):
                section = line[1:-1].strip().lower()
                continue
            if section in {"dependencies", "dev-dependencies", "build-dependencies"}:
                match = re.match(r"^([A-Za-z0-9_.-]+)\s*=\s*(.+)$", line)
                if match:
                    add("cargo", match.group(1), match.group(2).strip().strip('"'))
        return dependencies

    if name == "go.mod":
        for raw in text.splitlines():
            line = raw.strip()
            match = re.match(r"^require\s+([^\s]+)\s+([^\s]+)$", line)
            if match:
                add("go", match.group(1), match.group(2))
            elif line and not line.startswith(("require", "module", "go ", ")", "//")):
                parts = line.split()
                if len(parts) >= 2 and "/" in parts[0]:
                    add("go", parts[0], parts[1])
        return dependencies

    if name == "gemfile":
        for raw in text.splitlines():
            match = re.match(r"^\s*gem\s+['\"]([^'\"]+)['\"](?:\s*,\s*['\"]([^'\"]+)['\"])?", raw)
            if match:
                add("rubygems", match.group(1), match.group(2) or "*")
        return dependencies

    if name == "composer.json":
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return dependencies
        for section in ("require", "require-dev"):
            values = data.get(section)
            if isinstance(values, dict):
                for package, spec in values.items():
                    if not str(package).startswith("php"):
                        add("composer", str(package), str(spec))
        return dependencies

    if name == "pom.xml":
        for block in re.findall(r"(?s)<dependency>(.*?)</dependency>", text):
            artifact = re.search(r"<artifactId>\s*([^<]+)\s*</artifactId>", block)
            version = re.search(r"<version>\s*([^<]+)\s*</version>", block)
            if artifact:
                add("maven", artifact.group(1).strip(), version.group(1).strip() if version else "*")
        return dependencies

    if name in {"build.gradle", "build.gradle.kts"}:
        pattern = re.compile(
            r"(?:implementation|api|compile|runtimeOnly|testImplementation)\s*\(?\s*['\"]([^:'\"]+):([^:'\"]+):([^'\"]+)['\"]"
        )
        for match in pattern.finditer(text):
            add("gradle", f"{match.group(1)}:{match.group(2)}", match.group(3))
        return dependencies

    if name in {"environment.yml", "environment.yaml"}:
        in_dependencies = False
        for raw in text.splitlines():
            line = raw.strip()
            if line == "dependencies:":
                in_dependencies = True
                continue
            if in_dependencies and line.startswith("- "):
                package = line[2:].strip()
                if package.startswith("pip:"):
                    continue
                package = package.split("[", 1)[0]
                if "=" in package:
                    package_name, spec = package.split("=", 1)
                    add("conda", package_name, spec)
                elif ">" in package or "<" in package:
                    add("conda", re.split(r"[<>]", package, 1)[0], package)
                else:
                    add("conda", package)
            elif in_dependencies and line and not line.startswith("#") and not line.startswith("-"):
                in_dependencies = False
        return dependencies

    if name == "pipfile":
        section = ""
        for raw in text.splitlines():
            line = raw.strip()
            if line.startswith("[") and line.endswith("]"):
                section = line[1:-1].strip().lower()
                continue
            if section in {"packages", "dev-packages"}:
                match = re.match(r"^([A-Za-z0-9_.-]+)\s*=\s*(.+)$", line)
                if match:
                    add("pipenv", match.group(1), match.group(2).strip().strip('"'))
        return dependencies

    return dependencies


class RepositoryIndexer:
    """Walk a repository and build a compact, offline-queryable index."""

    def __init__(self, limits: Optional[RepositoryLimits] = None):
        self.limits = limits or RepositoryLimits()

    def index(self, root: Path, label: str = "repository") -> IndexResult:
        root = Path(root).resolve()
        if not root.is_dir():
            raise RepositoryImportError(f"Repository root is not a directory: {root}")

        candidates = self._collect_candidates(root)
        total_bytes = 0
        for _, absolute in candidates:
            try:
                total_bytes += absolute.stat().st_size
            except OSError:
                continue

        if len(candidates) > self.limits.max_repo_files:
            raise RepositoryLimitError(
                f"Repository has {len(candidates)} files, above the limit of "
                f"{self.limits.max_repo_files}."
            )
        if total_bytes > self.limits.max_repo_bytes:
            raise RepositoryLimitError(
                f"Repository is {total_bytes} bytes, above the limit of "
                f"{self.limits.max_repo_bytes} bytes."
            )

        result = IndexResult(total_bytes=total_bytes)
        content_bytes = 0
        symbol_limit = self.limits.max_symbols
        dependency_limit = self.limits.max_dependencies
        readme_text: Optional[str] = None

        for relative, absolute in candidates:
            if len(result.files) >= self.limits.max_indexed_files:
                result.truncated = True
                break
            if _is_binary_extension(relative):
                result.skipped_binary += 1
                continue
            if _is_excluded_file(relative):
                result.skipped_secret += 1
                continue

            try:
                size = absolute.stat().st_size
                with absolute.open("rb") as handle:
                    data = handle.read(self.limits.max_file_bytes)
            except OSError:
                continue

            file_truncated = size > len(data)
            if file_truncated:
                result.truncated = True
            if _looks_binary(data):
                result.skipped_binary += 1
                continue

            text = data.decode("utf-8", errors="replace")
            replacement_ratio = text.count("\ufffd") / max(len(text), 1)
            if replacement_ratio > 0.2:
                result.skipped_binary += 1
                continue

            language = detect_language(relative)
            is_secret = _contains_secret_content(text)
            content = ""
            if is_secret:
                result.skipped_secret += 1
            elif content_bytes + len(text) <= self.limits.max_total_indexed_bytes:
                content = text
                content_bytes += len(text)
            else:
                result.truncated = True

            line_count = text.count("\n") + 1 if text else 0
            result.files.append(
                IndexedFile(
                    path=relative,
                    language=language,
                    size=size,
                    line_count=line_count,
                    content=content,
                    content_hash=hashlib.sha1(data).hexdigest(),
                    is_secret=is_secret,
                )
            )
            result.languages[language] = result.languages.get(language, 0) + 1

            name = PurePosixPath(relative).name.lower()
            if readme_text is None and name in README_NAMES:
                result.readme_path = relative
                readme_text = text[:8000]

            if content and len(result.symbols) < symbol_limit:
                result.symbols.extend(
                    _extract_symbols(relative, content, symbol_limit - len(result.symbols))
                )
            if content and len(result.dependencies) < dependency_limit:
                for dependency in _parse_dependencies(relative, content):
                    if len(result.dependencies) >= dependency_limit:
                        break
                    result.dependencies.append(dependency)

            if PurePosixPath(relative).name.lower() in ENTRY_POINT_NAMES:
                result.entry_points.append(relative)

        if not result.files:
            raise RepositoryImportError(
                f"No indexable text files were found in {label} after excluding "
                "binaries, dependency folders, caches and secret files."
            )

        if readme_text:
            result.description = _extract_readme_description(readme_text)

        # Deduplicate dependency entries while preserving discovery order.
        seen_dependencies = set()
        unique_dependencies: List[IndexedDependency] = []
        for dependency in result.dependencies:
            key = (
                dependency.ecosystem,
                dependency.name,
                dependency.spec,
                dependency.source_file,
            )
            if key in seen_dependencies:
                continue
            seen_dependencies.add(key)
            unique_dependencies.append(dependency)
        result.dependencies = unique_dependencies
        result.entry_points = result.entry_points[:20]
        return result

    def _collect_candidates(self, root: Path) -> List[Tuple[str, Path]]:
        candidates: List[Tuple[str, Path]] = []
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            dirnames[:] = sorted(
                name
                for name in dirnames
                if not _is_excluded_dir(name)
                and not os.path.islink(os.path.join(dirpath, name))
            )
            for filename in sorted(filenames):
                absolute = Path(dirpath) / filename
                if absolute.is_symlink():
                    continue
                try:
                    relative = absolute.relative_to(root).as_posix()
                except ValueError:
                    continue
                if _is_excluded_file(relative):
                    continue
                candidates.append((relative, absolute))
        return candidates


# ---------------------------------------------------------------------------
# SQLite store
# ---------------------------------------------------------------------------

SCHEMA = """
CREATE TABLE IF NOT EXISTS phase2_repositories (
    repo_id TEXT PRIMARY KEY,
    source_type TEXT NOT NULL,
    source_url TEXT NOT NULL,
    owner TEXT NOT NULL,
    name TEXT NOT NULL,
    full_name TEXT NOT NULL,
    description TEXT,
    readme_path TEXT,
    imported_at TEXT NOT NULL,
    file_count INTEGER NOT NULL DEFAULT 0,
    content_file_count INTEGER NOT NULL DEFAULT 0,
    chunk_count INTEGER NOT NULL DEFAULT 0,
    symbol_count INTEGER NOT NULL DEFAULT 0,
    total_bytes INTEGER NOT NULL DEFAULT 0,
    languages_json TEXT NOT NULL DEFAULT '{}',
    truncated INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'ready'
);
CREATE TABLE IF NOT EXISTS phase2_files (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    repo_id TEXT NOT NULL,
    path TEXT NOT NULL,
    language TEXT NOT NULL,
    size INTEGER NOT NULL DEFAULT 0,
    line_count INTEGER NOT NULL DEFAULT 0,
    content TEXT NOT NULL DEFAULT '',
    content_hash TEXT NOT NULL DEFAULT '',
    is_secret INTEGER NOT NULL DEFAULT 0,
    UNIQUE (repo_id, path)
);
CREATE TABLE IF NOT EXISTS phase2_symbols (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    repo_id TEXT NOT NULL,
    file_path TEXT NOT NULL,
    kind TEXT NOT NULL,
    name TEXT NOT NULL,
    line INTEGER NOT NULL DEFAULT 0,
    signature TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS phase2_dependencies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    repo_id TEXT NOT NULL,
    ecosystem TEXT NOT NULL,
    name TEXT NOT NULL,
    spec TEXT NOT NULL DEFAULT '*',
    source_file TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_phase2_files_repo ON phase2_files(repo_id);
CREATE INDEX IF NOT EXISTS idx_phase2_symbols_repo ON phase2_symbols(repo_id);
CREATE INDEX IF NOT EXISTS idx_phase2_dependencies_repo ON phase2_dependencies(repo_id);
"""


class RepositoryStore:
    """Persistence for imported repositories inside the existing SQLite DB."""

    def __init__(self, db_path: Path = DATABASE_PATH):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(str(self.db_path), timeout=30)
        connection.row_factory = sqlite3.Row
        return connection

    def _init_schema(self) -> None:
        with self._connect() as connection:
            connection.executescript(SCHEMA)
            connection.commit()

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> RepositoryRecord:
        try:
            languages = json.loads(row["languages_json"] or "{}")
        except json.JSONDecodeError:
            languages = {}
        return RepositoryRecord(
            repo_id=row["repo_id"],
            source_type=row["source_type"],
            source_url=row["source_url"],
            owner=row["owner"],
            name=row["name"],
            full_name=row["full_name"],
            description=row["description"],
            readme_path=row["readme_path"],
            imported_at=row["imported_at"],
            file_count=int(row["file_count"]),
            content_file_count=int(row["content_file_count"]),
            chunk_count=int(row["chunk_count"]),
            symbol_count=int(row["symbol_count"]),
            total_bytes=int(row["total_bytes"]),
            languages={str(key): int(value) for key, value in languages.items()},
            truncated=bool(row["truncated"]),
            status=row["status"],
        )

    def list_repositories(self) -> List[RepositoryRecord]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM phase2_repositories ORDER BY full_name COLLATE NOCASE"
            ).fetchall()
        return [self._row_to_record(row) for row in rows]

    def get_repository(self, repo_id: str) -> Optional[RepositoryRecord]:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM phase2_repositories WHERE repo_id = ?", (repo_id,)
            ).fetchone()
        return self._row_to_record(row) if row else None

    def find_by_source(self, source_url: str) -> Optional[RepositoryRecord]:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM phase2_repositories WHERE source_url = ?", (source_url,)
            ).fetchone()
        return self._row_to_record(row) if row else None

    def delete_repository(self, repo_id: str) -> bool:
        with self._connect() as connection:
            cursor = connection.execute(
                "DELETE FROM phase2_repositories WHERE repo_id = ?", (repo_id,)
            )
            if cursor.rowcount == 0:
                return False
            connection.execute("DELETE FROM phase2_files WHERE repo_id = ?", (repo_id,))
            connection.execute("DELETE FROM phase2_symbols WHERE repo_id = ?", (repo_id,))
            connection.execute("DELETE FROM phase2_dependencies WHERE repo_id = ?", (repo_id,))
            connection.commit()
        return True

    def insert_index(
        self,
        record: RepositoryRecord,
        files: Sequence[IndexedFile],
        symbols: Sequence[IndexedSymbol],
        dependencies: Sequence[IndexedDependency],
    ) -> None:
        with self._connect() as connection:
            connection.execute("DELETE FROM phase2_symbols WHERE repo_id = ?", (record.repo_id,))
            connection.execute("DELETE FROM phase2_dependencies WHERE repo_id = ?", (record.repo_id,))
            connection.execute("DELETE FROM phase2_files WHERE repo_id = ?", (record.repo_id,))
            connection.execute("DELETE FROM phase2_repositories WHERE repo_id = ?", (record.repo_id,))
            connection.execute(
                """
                INSERT INTO phase2_repositories (
                    repo_id, source_type, source_url, owner, name, full_name,
                    description, readme_path, imported_at, file_count,
                    content_file_count, chunk_count, symbol_count, total_bytes,
                    languages_json, truncated, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.repo_id,
                    record.source_type,
                    record.source_url,
                    record.owner,
                    record.name,
                    record.full_name,
                    record.description,
                    record.readme_path,
                    record.imported_at,
                    record.file_count,
                    record.content_file_count,
                    record.chunk_count,
                    record.symbol_count,
                    record.total_bytes,
                    json.dumps(record.languages, sort_keys=True),
                    1 if record.truncated else 0,
                    record.status,
                ),
            )
            connection.executemany(
                """
                INSERT INTO phase2_files (
                    repo_id, path, language, size, line_count, content,
                    content_hash, is_secret
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        record.repo_id,
                        item.path,
                        item.language,
                        item.size,
                        item.line_count,
                        item.content,
                        item.content_hash,
                        1 if item.is_secret else 0,
                    )
                    for item in files
                ],
            )
            connection.executemany(
                """
                INSERT INTO phase2_symbols (
                    repo_id, file_path, kind, name, line, signature
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        record.repo_id,
                        item.file_path,
                        item.kind,
                        item.name,
                        item.line,
                        item.signature,
                    )
                    for item in symbols
                ],
            )
            connection.executemany(
                """
                INSERT INTO phase2_dependencies (
                    repo_id, ecosystem, name, spec, source_file
                ) VALUES (?, ?, ?, ?, ?)
                """,
                [
                    (
                        record.repo_id,
                        item.ecosystem,
                        item.name,
                        item.spec,
                        item.source_file,
                    )
                    for item in dependencies
                ],
            )
            connection.commit()

    def files(self, repo_id: str) -> List[sqlite3.Row]:
        with self._connect() as connection:
            return connection.execute(
                "SELECT * FROM phase2_files WHERE repo_id = ? ORDER BY path COLLATE NOCASE",
                (repo_id,),
            ).fetchall()

    def file_by_path(self, repo_id: str, path: str) -> Optional[sqlite3.Row]:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM phase2_files WHERE repo_id = ? AND path = ?",
                (repo_id, path),
            ).fetchone()
        return row

    def symbols(self, repo_id: str) -> List[sqlite3.Row]:
        with self._connect() as connection:
            return connection.execute(
                "SELECT * FROM phase2_symbols WHERE repo_id = ? "
                "ORDER BY file_path COLLATE NOCASE, line, name",
                (repo_id,),
            ).fetchall()

    def symbols_for_file(self, repo_id: str, file_path: str) -> List[sqlite3.Row]:
        with self._connect() as connection:
            return connection.execute(
                "SELECT * FROM phase2_symbols WHERE repo_id = ? AND file_path = ? "
                "ORDER BY line, name",
                (repo_id, file_path),
            ).fetchall()

    def dependencies(self, repo_id: str) -> List[sqlite3.Row]:
        with self._connect() as connection:
            return connection.execute(
                "SELECT * FROM phase2_dependencies WHERE repo_id = ? "
                "ORDER BY ecosystem COLLATE NOCASE, name COLLATE NOCASE",
                (repo_id,),
            ).fetchall()


# ---------------------------------------------------------------------------
# Manager: import + facts + queries
# ---------------------------------------------------------------------------


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _slug(text: str) -> str:
    value = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return value[:60] or "repo"


def _human_size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / (1024 * 1024):.1f} MB"


class RepositoryManager:
    """Owns imports, persistence, dynamic facts and evidence-based queries."""

    def __init__(
        self,
        db_path: Path = DATABASE_PATH,
        work_dir: Path = IMPORT_WORK_DIR,
        limits: Optional[RepositoryLimits] = None,
    ):
        self.store = RepositoryStore(Path(db_path))
        self.work_dir = Path(work_dir)
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self.limits = limits or RepositoryLimits()
        self.indexer = RepositoryIndexer(self.limits)
        # The 18 domain rules are shared; the facts are per repository.
        self._rules = KnowledgeBase.from_directory(KNOWLEDGE_DIR).rules
        self._fact_cache: Dict[str, List[Fact]] = {}
        self._kb_cache: Dict[str, KnowledgeBase] = {}
        self._fact_by_id: Dict[str, Fact] = {}
        self._lock = threading.RLock()

    # -- discovery ---------------------------------------------------------

    def list_repositories(self) -> List[RepositoryRecord]:
        return self.store.list_repositories()

    def get_repository(self, repo_id: str) -> Optional[RepositoryRecord]:
        return self.store.get_repository(repo_id)

    def is_imported(self, repo_id: str) -> bool:
        return self.store.get_repository(repo_id) is not None

    def delete_repository(self, repo_id: str) -> bool:
        deleted = self.store.delete_repository(repo_id)
        if deleted:
            self._invalidate(repo_id)
        return deleted

    def _invalidate(self, repo_id: Optional[str] = None) -> None:
        with self._lock:
            if repo_id is None:
                self._fact_cache.clear()
                self._kb_cache.clear()
                self._fact_by_id.clear()
                return
            self._fact_cache.pop(repo_id, None)
            self._kb_cache.pop(repo_id, None)
            self._fact_by_id = {
                key: value
                for key, value in self._fact_by_id.items()
                if not key.startswith(self._fact_prefix(repo_id))
            }

    # -- imports -----------------------------------------------------------

    def import_github(
        self,
        url: str,
        progress: Optional[Callable[[str, int, str], None]] = None,
    ) -> RepositoryRecord:
        location = validate_github_url(url)
        if self.store.get_repository(location.repo_id):
            raise DuplicateRepositoryError(
                f"{location.full_name} is already imported."
            )
        self._notify(progress, "validated", 5, "GitHub URL validated.")
        clone_root = Path(tempfile.mkdtemp(prefix="git-", dir=str(self.work_dir)))
        try:
            destination = clone_root / "repo"
            self._notify(progress, "cloning", 20, "Cloning the repository with Git CLI…")
            self._run_git_clone(location.canonical_url, destination)
            self._remove_git_metadata(destination)
            self._notify(progress, "indexing", 55, "Scanning files and building the index…")
            index = self.indexer.index(destination, label=location.full_name)
            record = self._build_record(
                repo_id=location.repo_id,
                source_type="github",
                source_url=location.canonical_url,
                owner=location.owner,
                name=location.repo,
                full_name=location.full_name,
                index=index,
            )
            self._notify(progress, "storing", 85, "Saving metadata to the local database…")
            self._persist(record, index)
            self._notify(progress, "done", 100, f"Imported {location.full_name}.")
            return record
        finally:
            shutil.rmtree(clone_root, ignore_errors=True)

    def import_folder(
        self,
        source: str,
        progress: Optional[Callable[[str, int, str], None]] = None,
    ) -> RepositoryRecord:
        root = normalize_source_path(source)
        if not root.is_dir():
            raise RepositoryValidationError(f"Local source is not a folder: {root}")
        if root == Path(root.anchor):
            raise RepositoryValidationError("Refusing to import a filesystem root folder.")
        source_key = str(root)
        if self.store.find_by_source(source_key):
            raise DuplicateRepositoryError(f"This folder is already imported: {root}")
        self._notify(progress, "validated", 5, "Local folder validated.")
        repo_id = self._next_local_id("local", root.name, source_key)
        self._notify(progress, "indexing", 35, "Scanning files and building the index…")
        index = self.indexer.index(root, label=root.name)
        record = self._build_record(
            repo_id=repo_id,
            source_type="folder",
            source_url=source_key,
            owner="local",
            name=root.name,
            full_name=root.name,
            index=index,
        )
        self._notify(progress, "storing", 85, "Saving metadata to the local database…")
        self._persist(record, index)
        self._notify(progress, "done", 100, f"Imported {record.full_name}.")
        return record

    def import_zip(
        self,
        source: str,
        progress: Optional[Callable[[str, int, str], None]] = None,
    ) -> RepositoryRecord:
        archive = normalize_source_path(source)
        if not archive.is_file():
            raise RepositoryValidationError(f"ZIP source is not a file: {archive}")
        source_key = str(archive)
        if self.store.find_by_source(source_key):
            raise DuplicateRepositoryError(f"This ZIP archive is already imported: {archive}")
        self._notify(progress, "validated", 5, "ZIP archive validated.")
        repo_id = self._next_local_id("zip", archive.stem, source_key)
        extract_root = Path(tempfile.mkdtemp(prefix="zip-", dir=str(self.work_dir)))
        try:
            self._notify(progress, "extracting", 20, "Extracting the ZIP archive safely…")
            unpacked = extract_root / "repo"
            unpacked.mkdir(parents=True, exist_ok=True)
            self._safe_extract_zip(archive, unpacked)
            root = self._collapse_single_directory(unpacked)
            self._notify(progress, "indexing", 50, "Scanning files and building the index…")
            index = self.indexer.index(root, label=archive.name)
            record = self._build_record(
                repo_id=repo_id,
                source_type="zip",
                source_url=source_key,
                owner="archive",
                name=archive.stem,
                full_name=archive.stem,
                index=index,
            )
            self._notify(progress, "storing", 85, "Saving metadata to the local database…")
            self._persist(record, index)
            self._notify(progress, "done", 100, f"Imported {record.full_name}.")
            return record
        finally:
            shutil.rmtree(extract_root, ignore_errors=True)

    def _next_local_id(self, prefix: str, name: str, source_key: str) -> str:
        if self.store.find_by_source(source_key):
            raise DuplicateRepositoryError("This local source is already imported.")
        base = f"{prefix}:{_slug(name)}"
        candidate = base
        suffix = 2
        while self.store.get_repository(candidate):
            candidate = f"{base}-{suffix}"
            suffix += 1
        return candidate

    def _build_record(
        self,
        repo_id: str,
        source_type: str,
        source_url: str,
        owner: str,
        name: str,
        full_name: str,
        index: IndexResult,
    ) -> RepositoryRecord:
        return RepositoryRecord(
            repo_id=repo_id,
            source_type=source_type,
            source_url=source_url,
            owner=owner,
            name=name,
            full_name=full_name,
            description=index.description,
            readme_path=index.readme_path,
            imported_at=_now_iso(),
            file_count=index.file_count,
            content_file_count=index.content_file_count,
            chunk_count=index.chunk_count,
            symbol_count=index.symbol_count,
            total_bytes=index.total_bytes,
            languages=dict(index.languages),
            truncated=index.truncated,
            status="ready",
        )

    def _persist(self, record: RepositoryRecord, index: IndexResult) -> None:
        try:
            self.store.insert_index(record, index.files, index.symbols, index.dependencies)
        except sqlite3.Error as exc:
            raise RepositoryImportError(f"Could not save the repository index: {exc}") from exc
        self._invalidate(record.repo_id)

    def _run_git_clone(self, url: str, destination: Path) -> None:
        arguments = [
            "git",
            "-c",
            "credential.helper=",
            "clone",
            "--depth",
            "1",
            "--single-branch",
            "--no-tags",
            "--",
            url,
            str(destination),
        ]
        environment = os.environ.copy()
        environment["GIT_TERMINAL_PROMPT"] = "0"
        environment["GIT_LFS_SKIP_SMUDGE"] = "1"
        try:
            completed = subprocess.run(
                arguments,
                capture_output=True,
                text=True,
                timeout=self.limits.clone_timeout,
                env=environment,
                shell=False,
            )
        except FileNotFoundError as exc:
            raise RepositoryImportError(
                "Git CLI is not installed. Install git or import a local folder/ZIP."
            ) from exc
        except subprocess.TimeoutExpired as exc:
            raise RepositoryImportError(
                f"Git clone timed out after {self.limits.clone_timeout} seconds."
            ) from exc
        except OSError as exc:
            raise RepositoryImportError(f"Git clone could not start: {exc}") from exc

        if completed.returncode != 0:
            detail = (completed.stderr or "").strip().splitlines()
            detail_text = detail[-1][:300] if detail else "unknown Git error"
            raise RepositoryImportError(
                "Git clone failed. A public GitHub URL needs internet access for the "
                f"initial import. Git said: {detail_text}"
            )
        if not destination.is_dir():
            raise RepositoryImportError("Git clone finished but produced no repository folder.")

    @staticmethod
    def _remove_git_metadata(root: Path) -> None:
        git_dir = root / ".git"
        if git_dir.exists():
            shutil.rmtree(git_dir, ignore_errors=True)

    def _safe_extract_zip(self, archive: Path, destination: Path) -> None:
        try:
            with zipfile.ZipFile(archive) as bundle:
                members = bundle.infolist()
                if len(members) > self.limits.max_zip_files:
                    raise RepositoryLimitError(
                        f"ZIP contains {len(members)} entries, above the limit of "
                        f"{self.limits.max_zip_files}."
                    )
                declared_size = sum(item.file_size for item in members)
                if declared_size > self.limits.max_zip_bytes:
                    raise RepositoryLimitError(
                        f"ZIP expands to {declared_size} bytes, above the limit of "
                        f"{self.limits.max_zip_bytes} bytes."
                    )
                destination_root = destination.resolve()
                copied = 0
                for member in members:
                    name = member.filename.replace("\\", "/")
                    if not name or name.startswith("/"):
                        raise RepositoryValidationError("ZIP contains an unsafe absolute path.")
                    parts = PurePosixPath(name).parts
                    if ".." in parts:
                        raise RepositoryValidationError("ZIP contains a path traversal entry.")
                    target = (destination / name).resolve()
                    if target != destination_root and destination_root not in target.parents:
                        raise RepositoryValidationError("ZIP entry escapes the extraction folder.")
                    if member.is_dir():
                        target.mkdir(parents=True, exist_ok=True)
                        continue
                    mode = (member.external_attr >> 16) & 0o170000
                    if mode == 0o120000:
                        raise RepositoryValidationError("ZIP contains a symbolic link.")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with bundle.open(member) as source, target.open("wb") as output:
                        while True:
                            chunk = source.read(64 * 1024)
                            if not chunk:
                                break
                            copied += len(chunk)
                            if copied > self.limits.max_zip_bytes:
                                raise RepositoryLimitError(
                                    "ZIP expands beyond the configured extraction limit."
                                )
                            output.write(chunk)
        except zipfile.BadZipFile as exc:
            raise RepositoryValidationError("The selected file is not a valid ZIP archive.") from exc
        except RuntimeError as exc:
            # Our own limit/validation errors inherit RuntimeError. Re-raise
            # them unchanged so callers see the accurate reason.
            if isinstance(exc, RepositoryError):
                raise
            raise RepositoryValidationError(
                "The ZIP archive is encrypted or cannot be read."
            ) from exc

    @staticmethod
    def _collapse_single_directory(root: Path) -> Path:
        children = [child for child in root.iterdir()]
        directories = [child for child in children if child.is_dir()]
        files = [child for child in children if child.is_file()]
        if len(directories) == 1 and not files:
            return directories[0]
        return root

    # -- dynamic facts -----------------------------------------------------

    @staticmethod
    def _fact_prefix(repo_id: str) -> str:
        return f"P2-{hashlib.sha1(repo_id.encode('utf-8')).hexdigest()[:10]}-"

    def dynamic_facts(self, repo_id: str) -> List[Fact]:
        with self._lock:
            cached = self._fact_cache.get(repo_id)
            if cached is not None:
                return list(cached)

        record = self.store.get_repository(repo_id)
        if record is None:
            return []

        prefix = self._fact_prefix(repo_id)
        counter = 0
        facts: List[Fact] = []

        def add(predicate: str, arguments: Sequence[Any], text: str) -> None:
            nonlocal counter
            counter += 1
            fact = Fact(
                id=f"{prefix}{counter:03d}",
                atom=Atom(predicate, tuple(arguments)),
                source="Phase 2 dynamic index (phase2_repositories, phase2_files tables)",
                text=text,
            )
            facts.append(fact)

        add(
            "indexed_repository",
            (repo_id,),
            f"The Phase 2 dynamic index contains {record.full_name}.",
        )
        add(
            "repo_owner",
            (repo_id, record.owner),
            f"{record.full_name} is owned by {record.owner}.",
        )
        if record.description:
            add(
                "repo_description",
                (repo_id, record.description),
                f"Description of {record.full_name}: {record.description}",
            )
        add(
            "repo_source_type",
            (repo_id, record.source_type),
            f"{record.full_name} was imported from a {record.source_type} source.",
        )
        add(
            "repo_source",
            (repo_id, record.source_url),
            f"{record.full_name} was imported from {record.source_url}.",
        )
        add(
            "repo_imported_at",
            (repo_id, record.imported_at),
            f"{record.full_name} was indexed at {record.imported_at}.",
        )
        add(
            "repo_file_count",
            (repo_id, record.file_count),
            f"{record.full_name} has {record.file_count} indexed files.",
        )
        add(
            "repo_chunk_count",
            (repo_id, record.chunk_count),
            f"{record.full_name} has {record.chunk_count} indexed chunks.",
        )
        add(
            "repo_symbol_count",
            (repo_id, record.symbol_count),
            f"{record.full_name} has {record.symbol_count} indexed symbols.",
        )
        for language, count in sorted(record.languages.items()):
            add(
                "repo_language_count",
                (repo_id, language, count),
                f"{record.full_name} has {count} indexed {language} file(s).",
            )
        if record.readme_path:
            add(
                "repo_has_readme",
                (repo_id, record.readme_path),
                f"{record.full_name} has a README at {record.readme_path}.",
            )
        for path in self._entry_points(repo_id):
            add(
                "repo_entry_point",
                (repo_id, path),
                f"{record.full_name} has an entry point at {path}.",
            )
        for dependency in self.store.dependencies(repo_id):
            add(
                "repo_dependency",
                (
                    repo_id,
                    dependency["ecosystem"],
                    dependency["name"],
                    dependency["spec"],
                ),
                f"{record.full_name} declares {dependency['name']} "
                f"({dependency['spec']}) for {dependency['ecosystem']}.",
            )

        with self._lock:
            self._fact_cache[repo_id] = list(facts)
            for fact in facts:
                self._fact_by_id[fact.id] = fact
        return facts

    def knowledge_base(self, repo_id: str) -> KnowledgeBase:
        with self._lock:
            cached = self._kb_cache.get(repo_id)
            if cached is not None:
                return cached
        kb = KnowledgeBase(self.dynamic_facts(repo_id), self._rules)
        with self._lock:
            self._kb_cache[repo_id] = kb
        return kb

    def fact_by_id(self, fact_id: str) -> Optional[Fact]:
        with self._lock:
            cached = self._fact_by_id.get(fact_id)
        if cached is not None:
            return cached
        for record in self.store.list_repositories():
            for fact in self.dynamic_facts(record.repo_id):
                if fact.id == fact_id:
                    return fact
        return None

    def all_facts(self) -> List[Fact]:
        facts: List[Fact] = []
        for record in self.store.list_repositories():
            facts.extend(self.dynamic_facts(record.repo_id))
        return facts

    # -- evidence-based queries -------------------------------------------

    def _entry_points(self, repo_id: str) -> List[str]:
        return [
            row["path"]
            for row in self.store.files(repo_id)
            if PurePosixPath(row["path"]).name.lower() in ENTRY_POINT_NAMES
        ][:20]

    def _repo_or_missing(self, repo_id: str) -> Optional[QueryAnswer]:
        if self.store.get_repository(repo_id) is not None:
            return None
        return QueryAnswer(
            status="missing",
            text=f"I do not have an imported index for {repo_id}.",
        )

    def structure(self, repo_id: str, max_depth: int = 4, max_entries: int = 250) -> QueryAnswer:
        record = self.store.get_repository(repo_id)
        if record is None:
            return QueryAnswer("missing", f"I do not have an imported index for {repo_id}.")
        files = self.store.files(repo_id)
        if not files:
            return QueryAnswer("missing", f"No files are indexed for {record.full_name}.")

        tree: Dict[str, Any] = {}
        languages = {row["path"]: row["language"] for row in files}
        for row in files:
            node = tree
            parts = row["path"].split("/")
            for part in parts[:-1]:
                node = node.setdefault(part + "/", {})
            node[parts[-1]] = None

        lines = [
            f"Repository structure for {record.full_name} "
            f"({record.file_count} files, max depth {max_depth}):"
        ]

        def walk(node: Dict[str, Any], prefix: str, depth: int) -> None:
            for name in sorted(node, key=lambda item: (not item.endswith("/"), item.lower())):
                if len(lines) >= max_entries:
                    lines.append(prefix + "… (truncated)")
                    return
                if name.endswith("/"):
                    lines.append(prefix + name)
                    if depth < max_depth:
                        walk(node[name], prefix + "  ", depth + 1)
                else:
                    language = languages.get(_join_path(prefix, name), "")
                    suffix = f"  [{language}]" if language else ""
                    lines.append(prefix + name + suffix)

        walk(tree, "", 1)
        facts = self._summary_facts(repo_id)
        return QueryAnswer("answered", "\n".join(lines), facts)

    def list_directory(self, repo_id: str, path: str = "") -> QueryAnswer:
        record = self.store.get_repository(repo_id)
        if record is None:
            return QueryAnswer("missing", f"I do not have an imported index for {repo_id}.")
        cleaned = _clean_relative_path(path)
        files = self.store.files(repo_id)
        if not files:
            return QueryAnswer("missing", f"No files are indexed for {record.full_name}.")

        prefix = cleaned + "/" if cleaned else ""
        if cleaned:
            has_prefix = any(row["path"].startswith(prefix) for row in files)
            exact_file = self.store.file_by_path(repo_id, cleaned)
            if not has_prefix:
                if exact_file:
                    return QueryAnswer(
                        "missing",
                        f"{cleaned} is a file, not a directory. Use 'explain file {cleaned}'.",
                    )
                return QueryAnswer(
                    "missing",
                    f"No indexed directory named '{cleaned}' exists in {record.full_name}.",
                )

        directories = set()
        direct_files = []
        for row in files:
            file_path = row["path"]
            if not file_path.startswith(prefix):
                continue
            remainder = file_path[len(prefix):]
            if not remainder:
                continue
            if "/" in remainder:
                directories.add(remainder.split("/", 1)[0] + "/")
            else:
                direct_files.append(row)

        if not directories and not direct_files:
            return QueryAnswer(
                "missing",
                f"No indexed contents were found in '{cleaned or '/'}' "
                f"of {record.full_name}.",
            )

        target = cleaned or "/"
        lines = [f"Contents of {record.full_name}:{target}"]
        for name in sorted(directories, key=str.lower):
            lines.append(f"- {name}")
        for row in sorted(direct_files, key=lambda item: item["path"].lower()):
            lines.append(
                f"- {PurePosixPath(row['path']).name} "
                f"({row['language']}, {_human_size(int(row['size']))})"
            )
        lines.append(
            f"{len(directories)} director{'y' if len(directories) == 1 else 'ies'}, "
            f"{len(direct_files)} file(s)."
        )
        facts = [
            self._ephemeral_fact(
                "repo_directory",
                (repo_id, cleaned or "/"),
                f"Directory {cleaned or '/'} exists in {record.full_name}.",
            )
        ]
        facts.extend(self._summary_facts(repo_id))
        return QueryAnswer("answered", "\n".join(lines), facts)

    def find_files(self, repo_id: str, query: str = "") -> QueryAnswer:
        record = self.store.get_repository(repo_id)
        if record is None:
            return QueryAnswer("missing", f"I do not have an imported index for {repo_id}.")
        files = self.store.files(repo_id)
        needle = (query or "").strip().strip("`'\"").lower()
        if needle:
            if any(character in needle for character in "*?["):
                matches = [
                    row for row in files if fnmatch.fnmatch(row["path"].lower(), needle)
                ]
            else:
                matches = [
                    row
                    for row in files
                    if needle in row["path"].lower()
                    or needle in PurePosixPath(row["path"]).name.lower()
                ]
        else:
            matches = list(files)
        if not matches:
            return QueryAnswer(
                "missing",
                f"No indexed file in {record.full_name} matches '{query}'.",
            )

        shown = matches[:50]
        heading = (
            f"Files matching '{query}' in {record.full_name}:"
            if query
            else f"Indexed files in {record.full_name}:"
        )
        lines = [heading]
        for row in shown:
            lines.append(
                f"- {row['path']} ({row['language']}, {_human_size(int(row['size']))})"
            )
        if len(matches) > len(shown):
            lines.append(f"… and {len(matches) - len(shown)} more.")
        facts = [
            self._ephemeral_fact(
                "repo_file",
                (repo_id, row["path"], row["language"]),
                f"{row['path']} is an indexed {row['language']} file in {record.full_name}.",
            )
            for row in shown[:20]
        ]
        return QueryAnswer("answered", "\n".join(lines), facts)

    def explain_file(self, repo_id: str, path: str) -> QueryAnswer:
        record = self.store.get_repository(repo_id)
        if record is None:
            return QueryAnswer("missing", f"I do not have an imported index for {repo_id}.")
        cleaned = _clean_relative_path(path)
        if not cleaned:
            return QueryAnswer(
                "missing",
                "Please name a file to explain, for example 'explain file src/app.py'.",
            )
        files = self.store.files(repo_id)
        matches = [row for row in files if row["path"] == cleaned]
        if not matches:
            matches = [
                row
                for row in files
                if row["path"].lower().endswith("/" + cleaned.lower())
            ]
        if not matches:
            matches = [row for row in files if cleaned.lower() in row["path"].lower()]
        if not matches:
            return QueryAnswer(
                "missing",
                f"No indexed file in {record.full_name} matches '{path}'.",
            )
        if len(matches) > 1:
            names = "\n".join(f"- {row['path']}" for row in matches[:20])
            return QueryAnswer(
                "missing",
                f"Multiple files match '{path}'. Please use an exact path:\n{names}",
            )

        row = matches[0]
        symbols = self.store.symbols_for_file(repo_id, row["path"])
        lines = [
            f"File explanation for {record.full_name}:{row['path']}",
            f"Language: {row['language']}",
            f"Size: {_human_size(int(row['size']))}",
            f"Lines: {row['line_count']}",
        ]
        if symbols:
            symbol_text = ", ".join(
                f"{item['kind']} {item['name']} (line {item['line']})"
                for item in symbols[:20]
            )
            lines.append(f"Symbols: {symbol_text}")
        else:
            lines.append("Symbols: none detected in the indexed content.")

        content = row["content"] or ""
        if row["is_secret"]:
            lines.append(
                "Content withheld: this file looked like it contained credentials or secrets."
            )
        elif not content:
            lines.append(
                "Content was not stored because the file exceeded a size or indexing budget."
            )
        else:
            purpose = _extract_file_purpose(content, row["language"])
            if purpose:
                lines.append(f"Purpose evidence: {purpose}")
            lines.append("Preview:")
            preview_lines = [
                (index, value)
                for index, value in enumerate(content.splitlines()[:60], start=1)
                if value.strip()
            ][:20]
            for index, value in preview_lines:
                lines.append(f"{index:4d} | {value[:160]}")

        facts = [
            self._ephemeral_fact(
                "repo_file",
                (repo_id, row["path"], row["language"]),
                f"{row['path']} is an indexed {row['language']} file in {record.full_name}.",
            )
        ]
        facts.extend(
            self._ephemeral_fact(
                "repo_symbol",
                (repo_id, item["file_path"], item["kind"], item["name"], item["line"]),
                f"{item['kind']} {item['name']} is defined in "
                f"{item['file_path']} at line {item['line']}.",
            )
            for item in symbols[:20]
        )
        return QueryAnswer("answered", "\n".join(lines), facts)

    def find_symbols(
        self, repo_id: str, query: str = "", kind: str = ""
    ) -> QueryAnswer:
        record = self.store.get_repository(repo_id)
        if record is None:
            return QueryAnswer("missing", f"I do not have an imported index for {repo_id}.")
        symbols = self.store.symbols(repo_id)
        needle = (query or "").strip().strip("`'\"").lower()
        wanted_kind = (kind or "").strip().lower()
        # Explicit plural aliases. Do not use endswith("s"): "class" ends in
        # "s" but is singular.
        wanted_kind = {
            "classes": "class",
            "functions": "function",
            "methods": "method",
            "symbols": "symbol",
            "interfaces": "interface",
            "types": "type",
            "structs": "struct",
            "enums": "enum",
            "traits": "trait",
        }.get(wanted_kind, wanted_kind)

        matches = []
        for row in symbols:
            if wanted_kind and row["kind"].lower() != wanted_kind:
                continue
            if needle:
                name = row["name"].lower()
                if any(character in needle for character in "*?["):
                    if not fnmatch.fnmatch(name, needle):
                        continue
                elif needle not in name:
                    continue
            matches.append(row)

        if not matches:
            label = f"{kind} " if kind else ""
            return QueryAnswer(
                "missing",
                f"No indexed {label}symbol matches '{query}' in {record.full_name}.",
            )

        shown = matches[:60]
        heading = (
            f"Symbols matching '{query}' in {record.full_name}:"
            if query or kind
            else f"Indexed symbols in {record.full_name}:"
        )
        lines = [heading]
        for row in shown:
            lines.append(
                f"- [{row['kind']}] {row['name']} — {row['file_path']}:{row['line']}"
            )
        if len(matches) > len(shown):
            lines.append(f"… and {len(matches) - len(shown)} more.")
        facts = [
            self._ephemeral_fact(
                "repo_symbol",
                (repo_id, row["file_path"], row["kind"], row["name"], row["line"]),
                f"{row['kind']} {row['name']} is defined in "
                f"{row['file_path']} at line {row['line']}.",
            )
            for row in shown[:30]
        ]
        return QueryAnswer("answered", "\n".join(lines), facts)

    def architecture(self, repo_id: str) -> QueryAnswer:
        record = self.store.get_repository(repo_id)
        if record is None:
            return QueryAnswer("missing", f"I do not have an imported index for {repo_id}.")
        files = self.store.files(repo_id)
        if not files:
            return QueryAnswer("missing", f"No files are indexed for {record.full_name}.")

        languages = sorted(
            record.languages.items(), key=lambda item: (-item[1], item[0])
        )
        top_level = Counter()
        root_files = 0
        for row in files:
            path = row["path"]
            if "/" in path:
                top_level[path.split("/", 1)[0]] += 1
            else:
                root_files += 1
        entry_points = self._entry_points(repo_id)
        dependencies = self.store.dependencies(repo_id)
        dependency_groups: Dict[str, List[str]] = {}
        for row in dependencies:
            dependency_groups.setdefault(row["ecosystem"], []).append(row["name"])
        symbols = self.store.symbols(repo_id)

        lines = [
            f"Architecture summary for {record.full_name} "
            "(built only from the local Phase 2 index):",
            f"- Source: {record.source_type} — {record.source_url}",
            f"- Indexed files: {record.file_count}; content chunks: {record.chunk_count}; "
            f"symbols: {record.symbol_count}; size: {_human_size(record.total_bytes)}",
        ]
        if languages:
            language_text = ", ".join(
                f"{language} ({count} file{'s' if count != 1 else ''})"
                for language, count in languages[:10]
            )
            lines.append(f"- Languages: {language_text}")
        else:
            lines.append("- Languages: none detected.")
        if top_level or root_files:
            directory_text = ", ".join(
                f"{name}/ ({count} file{'s' if count != 1 else ''})"
                for name, count in top_level.most_common(10)
            )
            if root_files:
                directory_text += (
                    (", " if directory_text else "")
                    + f"root ({root_files} file{'s' if root_files != 1 else ''})"
                )
            lines.append(f"- Top-level layout: {directory_text}")
        lines.append(
            "- Entry points: " + (", ".join(entry_points) if entry_points else "none detected")
        )
        if record.readme_path:
            description = record.description or "no prose description extracted"
            lines.append(f"- README: {record.readme_path} — {description}")
        else:
            lines.append("- README: no README file was indexed.")
        if dependency_groups:
            dependency_text = "; ".join(
                f"{ecosystem}: {', '.join(sorted(set(names))[:10])}"
                for ecosystem, names in sorted(dependency_groups.items())
            )
            lines.append(f"- Dependencies: {dependency_text}")
        else:
            lines.append("- Dependencies: no manifest dependencies were indexed.")
        if symbols:
            sample = ", ".join(
                f"{row['kind']} {row['name']} ({row['file_path']}:{row['line']})"
                for row in symbols[:10]
            )
            lines.append(f"- Main indexed symbols: {sample}")
        else:
            lines.append("- Main indexed symbols: none detected.")
        lines.append(
            "This is an evidence summary, not an AI-generated description. "
            "Ask 'why' to see the supporting facts."
        )

        facts = self._summary_facts(repo_id)
        facts.extend(self._language_facts(repo_id, limit=10))
        facts.extend(self._dependency_facts(repo_id, limit=25))
        return QueryAnswer("answered", "\n".join(lines), facts)

    def dependencies(self, repo_id: str) -> QueryAnswer:
        record = self.store.get_repository(repo_id)
        if record is None:
            return QueryAnswer("missing", f"I do not have an imported index for {repo_id}.")
        dependencies = self.store.dependencies(repo_id)
        if not dependencies:
            return QueryAnswer(
                "missing",
                f"No dependency manifest was indexed for {record.full_name}. "
                "I will not guess dependencies.",
            )
        groups: Dict[str, List[Any]] = {}
        for row in dependencies:
            groups.setdefault(row["ecosystem"], []).append(row)
        lines = [f"Dependencies declared in {record.full_name}:"]
        for ecosystem, rows in sorted(groups.items()):
            lines.append(f"{ecosystem}:")
            for row in rows[:60]:
                lines.append(
                    f"- {row['name']} {row['spec']} (from {row['source_file']})"
                )
            if len(rows) > 60:
                lines.append(f"… and {len(rows) - 60} more.")
        facts = self._dependency_facts(repo_id, limit=60)
        return QueryAnswer("answered", "\n".join(lines), facts)

    # -- fact helpers ------------------------------------------------------

    def _summary_facts(self, repo_id: str) -> List[Fact]:
        wanted = {
            "indexed_repository",
            "repo_file_count",
            "repo_chunk_count",
            "repo_symbol_count",
            "repo_has_readme",
        }
        return [fact for fact in self.dynamic_facts(repo_id) if fact.atom.predicate in wanted]

    def _language_facts(self, repo_id: str, limit: int = 10) -> List[Fact]:
        facts = [
            fact
            for fact in self.dynamic_facts(repo_id)
            if fact.atom.predicate == "repo_language_count"
        ]
        return facts[:limit]

    def _dependency_facts(self, repo_id: str, limit: int = 25) -> List[Fact]:
        facts = [
            fact
            for fact in self.dynamic_facts(repo_id)
            if fact.atom.predicate == "repo_dependency"
        ]
        return facts[:limit]

    @staticmethod
    def _ephemeral_fact(predicate: str, arguments: Sequence[Any], text: str) -> Fact:
        digest = hashlib.sha1(repr((predicate, tuple(arguments))).encode("utf-8")).hexdigest()
        return Fact(
            id=f"Q-{digest[:12]}",
            atom=Atom(predicate, tuple(arguments)),
            source="Phase 2 local repository index (query evidence)",
            text=text,
        )

    @staticmethod
    def _notify(
        progress: Optional[Callable[[str, int, str], None]],
        stage: str,
        percent: int,
        message: str,
    ) -> None:
        if progress is not None:
            progress(stage, percent, message)


def _join_path(prefix: str, name: str) -> str:
    cleaned = prefix.strip()
    if not cleaned:
        return name
    return cleaned.replace("  ", "/").strip("/") + "/" + name


def _clean_relative_path(path: str) -> str:
    cleaned = (path or "").strip().replace("\\", "/")
    cleaned = cleaned.strip("`'\"")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    cleaned = cleaned.strip("/")
    if not cleaned:
        return ""
    parts = [part for part in cleaned.split("/") if part not in {"", "."}]
    if any(part == ".." for part in parts):
        return ""
    return "/".join(parts)


def _extract_file_purpose(content: str, language: str) -> Optional[str]:
    if language == "python":
        match = re.search(r'(?s)("""|\'\'\')(.*?)\1', content)
        if match:
            text = " ".join(match.group(2).strip().split())
            if text:
                return text[:300]
        for raw in content.splitlines():
            line = raw.strip()
            if not line or line.startswith("#!"):
                continue
            if line.startswith("#"):
                return line.lstrip("#").strip()[:300]
            break
    if language in {"javascript", "typescript", "java", "c", "c++", "csharp", "go", "rust"}:
        match = re.search(r"(?s)/\*(.*?)\*/", content)
        if match:
            text = " ".join(match.group(1).strip(" *\n\t").split())
            if text:
                return text[:300]
        for raw in content.splitlines():
            line = raw.strip()
            if line.startswith("//"):
                return line.lstrip("/").strip()[:300]
            if line and not line.startswith(("/*", "*")):
                break
    return None


# ---------------------------------------------------------------------------
# Background import jobs
# ---------------------------------------------------------------------------


@dataclass
class ImportJob:
    id: str
    source_type: str
    source: str
    status: str = "queued"
    stage: str = "queued"
    progress: int = 0
    message: str = "Waiting to start."
    error: Optional[str] = None
    repo_id: Optional[str] = None
    repository: Optional[Dict[str, Any]] = None
    created_at: str = field(default_factory=_now_iso)
    updated_at: str = field(default_factory=_now_iso)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "job_id": self.id,
            "source_type": self.source_type,
            "source": self.source,
            "status": self.status,
            "stage": self.stage,
            "progress": self.progress,
            "message": self.message,
            "error": self.error,
            "repo_id": self.repo_id,
            "repository": dict(self.repository) if self.repository else None,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


class ImportJobManager:
    """Small in-memory job registry so the UI can show clone progress."""

    def __init__(self, manager: RepositoryManager):
        self.manager = manager
        self._jobs: Dict[str, ImportJob] = {}
        self._lock = threading.Lock()

    def submit(self, source_type: str, source: str) -> ImportJob:
        kind = (source_type or "").strip().lower()
        if kind not in {"url", "folder", "zip"}:
            raise RepositoryValidationError(
                "source_type must be 'url', 'folder' or 'zip'."
            )
        if not isinstance(source, str) or not source.strip():
            raise RepositoryValidationError("Import source is empty.")

        # Validate synchronously so obvious errors return immediately.
        if kind == "url":
            location = validate_github_url(source)
            if self.manager.store.get_repository(location.repo_id):
                raise DuplicateRepositoryError(f"{location.full_name} is already imported.")
        else:
            path = normalize_source_path(source)
            if kind == "folder" and not path.is_dir():
                raise RepositoryValidationError(f"Local source is not a folder: {path}")
            if kind == "zip" and not path.is_file():
                raise RepositoryValidationError(f"ZIP source is not a file: {path}")
            if self.manager.store.find_by_source(str(path)):
                raise DuplicateRepositoryError(
                    f"This {kind} source is already imported: {path}"
                )

        job = ImportJob(id=uuid.uuid4().hex, source_type=kind, source=source.strip())
        with self._lock:
            self._jobs[job.id] = job
            self._prune()
        thread = threading.Thread(target=self._run, args=(job,), daemon=True)
        thread.start()
        return job

    def get(self, job_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            job = self._jobs.get(job_id)
            return job.to_dict() if job else None

    def list_jobs(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [job.to_dict() for job in self._jobs.values()]

    def _run(self, job: ImportJob) -> None:
        def progress(stage: str, percent: int, message: str) -> None:
            with self._lock:
                job.stage = stage
                job.progress = max(0, min(100, int(percent)))
                job.message = message
                job.updated_at = _now_iso()

        try:
            with self._lock:
                job.status = "running"
                job.stage = "starting"
                job.progress = 2
                job.message = "Starting import…"
                job.updated_at = _now_iso()
            if job.source_type == "url":
                record = self.manager.import_github(job.source, progress)
            elif job.source_type == "folder":
                record = self.manager.import_folder(job.source, progress)
            else:
                record = self.manager.import_zip(job.source, progress)
            with self._lock:
                job.status = "succeeded"
                job.repo_id = record.repo_id
                job.repository = record.to_dict()
                job.progress = 100
                job.stage = "done"
                job.message = f"Imported {record.full_name}."
                job.updated_at = _now_iso()
        except Exception as exc:  # Keep the UI informed, never crash the server.
            with self._lock:
                job.status = "failed"
                job.error = str(exc)
                job.message = "Import failed."
                job.updated_at = _now_iso()

    def _prune(self) -> None:
        if len(self._jobs) <= 200:
            return
        ordered = sorted(self._jobs.values(), key=lambda item: item.created_at)
        for job in ordered[: len(self._jobs) - 200]:
            self._jobs.pop(job.id, None)
