"""Offline and no-LLM guard tests for Phase 2.

These tests statically inspect the Phase 2 Python source. They do not run the
server and they do not make network calls.
"""

import ast
from pathlib import Path

import pytest

PHASE2_ROOT = Path(__file__).resolve().parents[1]

FORBIDDEN_MODULES = {
    "openai",
    "anthropic",
    "google",
    "groq",
    "cohere",
    "transformers",
    "torch",
    "tensorflow",
    "sentence_transformers",
    "ollama",
    "llama_cpp",
    "litellm",
    "langchain",
    "rasa",
    "chatterbot",
    "requests",
    "httpx",
    "aiohttp",
    "urllib3",
    "urllib.request",
}


def python_files():
    return sorted(PHASE2_ROOT.rglob("*.py"))


def app_source_files():
    """Phase 2 application files, excluding the test suite itself."""
    return [path for path in python_files() if "tests" not in path.parts]



def imported_modules(path: Path):
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    modules = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                modules.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                modules.add(node.module)
    return modules


@pytest.mark.parametrize("path", python_files(), ids=lambda p: p.name)
def test_no_forbidden_imports(path: Path) -> None:
    for module in imported_modules(path):
        root = module.split(".")[0]
        assert module not in FORBIDDEN_MODULES, f"{path} imports {module}"
        assert root not in FORBIDDEN_MODULES, f"{path} imports {module}"


@pytest.mark.parametrize("path", app_source_files(), ids=lambda p: p.name)
def test_no_network_client_calls(path: Path) -> None:
    source = path.read_text(encoding="utf-8")
    # ``http.server`` is allowed: it serves the local UI. Network clients are not.
    assert "urlopen(" not in source, f"{path} uses urlopen()"
    assert "requests." not in source, f"{path} uses requests"
    assert "httpx." not in source, f"{path} uses httpx"


def test_app_has_no_api_keys() -> None:
    for path in app_source_files():
        source = path.read_text(encoding="utf-8")
        assert "GEMINI_API_KEY" not in source, f"{path} references GEMINI_API_KEY"
        assert "OPENAI_API_KEY" not in source, f"{path} references OPENAI_API_KEY"
