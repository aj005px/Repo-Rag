"""HTTP endpoint tests for the dynamic repository import API.

The test server runs on ``127.0.0.1`` with an ephemeral port and a temporary
SQLite database, so it never touches the real Phase 1 database or the network.
"""

import http.client
import json
import threading
import time
from pathlib import Path
from urllib.parse import quote

import pytest
from http.server import ThreadingHTTPServer

from phase2.app import AppState, Phase2Handler
from phase2.engine.repository import RepositoryLimits, RepositoryManager


def make_repo(root: Path) -> Path:
    repo = root / "api-demo"
    (repo / "src").mkdir(parents=True)
    (repo / "src" / "app.py").write_text(
        '"""API demo module."""\n\ndef main():\n    return 1\n', encoding="utf-8"
    )
    (repo / "src" / "utils.js").write_text(
        "export function helper() { return 1; }\n", encoding="utf-8"
    )
    (repo / "README.md").write_text(
        "# api-demo\n\nRepository used by the HTTP endpoint tests.\n", encoding="utf-8"
    )
    (repo / "requirements.txt").write_text("flask==3.0.0\n", encoding="utf-8")
    return repo


@pytest.fixture()
def live_server(tmp_path: Path):
    manager = RepositoryManager(
        db_path=tmp_path / "api.db",
        work_dir=tmp_path / "work",
        limits=RepositoryLimits(),
    )
    state = AppState(repository_manager=manager)
    handler = type(
        "TestPhase2Handler",
        (Phase2Handler,),
        {"state": state, "verbose": False},
    )
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server, manager, tmp_path
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def call(server, method: str, path: str, body=None):
    connection = http.client.HTTPConnection(
        "127.0.0.1", server.server_address[1], timeout=10
    )
    headers = {}
    payload = None
    if body is not None:
        payload = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    connection.request(method, path, body=payload, headers=headers)
    response = connection.getresponse()
    raw = response.read().decode("utf-8")
    connection.close()
    return response.status, json.loads(raw) if raw else {}


def wait_for_job(server, job_id: str) -> dict:
    deadline = time.time() + 10
    payload = {}
    while time.time() < deadline:
        status, payload = call(server, "GET", f"/api/phase2/imports/{job_id}")
        assert status == 200, payload
        if payload.get("status") in {"succeeded", "failed"}:
            return payload
        time.sleep(0.02)
    raise AssertionError(f"Import job did not finish: {payload}")


def test_health_reports_import_capability(live_server) -> None:
    server, _, _ = live_server
    status, payload = call(server, "GET", "/api/phase2/health")
    assert status == 200
    assert payload["status"] == "ok"
    assert payload["offline"] is True
    assert payload["imports"]["count"] == 0
    assert payload["knowledge"]["facts"] == 84


def test_repository_list_is_empty_before_import(live_server) -> None:
    server, _, _ = live_server
    status, payload = call(server, "GET", "/api/phase2/repositories")
    assert status == 200
    assert payload["count"] == 0
    assert payload["repositories"] == []


def test_import_endpoint_creates_and_lists_repository(live_server) -> None:
    server, manager, tmp_path = live_server
    repo = make_repo(tmp_path)

    status, payload = call(
        server,
        "POST",
        "/api/phase2/repositories/import",
        {"source_type": "folder", "source": str(repo)},
    )
    assert status == 202, payload
    job = payload["job"]
    assert job["status"] in {"queued", "running", "succeeded"}

    finished = wait_for_job(server, job["job_id"])
    assert finished["status"] == "succeeded", finished
    assert finished["repository"]["file_count"] == 4
    repo_id = finished["repo_id"]

    status, listing = call(server, "GET", "/api/phase2/repositories")
    assert status == 200
    assert listing["count"] == 1
    assert listing["repositories"][0]["repo_id"] == repo_id

    status, detail = call(
        server,
        "GET",
        "/api/phase2/repositories/detail?repo_id=" + quote(repo_id),
    )
    assert status == 200
    assert detail["repo_id"] == repo_id
    assert {item["path"] for item in detail["files"]} >= {"src/app.py"}

    status, chat = call(
        server,
        "POST",
        "/api/phase2/chat",
        {"message": f"how many files does {finished['repository']['full_name']} have"},
    )
    assert status == 200
    assert chat["status"] == "answered"
    assert "4 indexed file" in chat["answer"]


def test_import_endpoint_rejects_invalid_and_duplicate_sources(live_server) -> None:
    server, _, tmp_path = live_server
    repo = make_repo(tmp_path)

    status, payload = call(
        server,
        "POST",
        "/api/phase2/repositories/import",
        {"source_type": "url", "source": "http://gitlab.com/owner/repo"},
    )
    assert status == 400
    assert payload["reason"] == "validation"

    status, payload = call(
        server,
        "POST",
        "/api/phase2/repositories/import",
        {"source_type": "folder", "source": str(tmp_path / "missing")},
    )
    assert status == 400

    status, payload = call(
        server,
        "POST",
        "/api/phase2/repositories/import",
        {"source_type": "folder", "source": str(repo)},
    )
    assert status == 202
    job_id = payload["job"]["job_id"]
    assert wait_for_job(server, job_id)["status"] == "succeeded"

    status, payload = call(
        server,
        "POST",
        "/api/phase2/repositories/import",
        {"source_type": "folder", "source": str(repo)},
    )
    assert status == 409
    assert payload["reason"] == "duplicate"


def test_delete_endpoint_removes_repository(live_server) -> None:
    server, manager, tmp_path = live_server
    record = manager.import_folder(str(make_repo(tmp_path)))

    status, payload = call(
        server,
        "DELETE",
        "/api/phase2/repositories?repo_id=" + quote(record.repo_id),
    )
    assert status == 200
    assert payload["deleted"] is True
    assert manager.get_repository(record.repo_id) is None

    status, payload = call(
        server,
        "DELETE",
        "/api/phase2/repositories?repo_id=" + quote(record.repo_id),
    )
    assert status == 404


def test_unknown_endpoints_return_json_404(live_server) -> None:
    server, _, _ = live_server
    status, payload = call(server, "GET", "/api/phase2/nope")
    assert status == 404
    assert "error" in payload
    status, payload = call(server, "GET", "/api/phase2/imports/missing")
    assert status == 404
