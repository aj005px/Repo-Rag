"""A tiny, dependency-free HTTP server for the Phase 2 assistant.

Why not FastAPI here?

The Phase 2 app must be fast on a low-resource PC and must run offline. The
Python standard library server starts in milliseconds, uses very little memory,
and has no package installation step. It is enough for a local demonstration.
"""

import argparse
import json
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional, Tuple
from urllib.parse import parse_qs, urlsplit

from phase2.config import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    INTENT_THRESHOLD,
    KNOWLEDGE_DIR,
    MAX_BODY_BYTES,
    UI_DIR,
)
from phase2.engine.dialogue import DialogueManager
from phase2.engine.inference import engine_status
from phase2.engine.intent import IntentRecognizer
from phase2.engine.kb import KnowledgeBase
from phase2.engine.repository import (
    DuplicateRepositoryError,
    ImportJobManager,
    RepositoryError,
    RepositoryManager,
    RepositoryValidationError,
)
from phase2.engine.terms import Rule


class AppState:
    def __init__(self, repository_manager: Optional[RepositoryManager] = None) -> None:
        self.kb = KnowledgeBase.from_directory(KNOWLEDGE_DIR)
        self.recognizer = IntentRecognizer(
            KNOWLEDGE_DIR / "intents.json", threshold=INTENT_THRESHOLD
        )
        # Imported repository metadata is stored in the existing SQLite
        # database. Tests can inject a temporary manager.
        self.repositories = repository_manager or RepositoryManager()
        self.import_jobs = ImportJobManager(self.repositories)
        self.dialogue = DialogueManager(self.kb, self.recognizer, self.repositories)

    def health(self) -> Dict[str, Any]:
        imported = self.repositories.list_repositories()
        return {
            "status": "ok",
            "mode": "phase2-logic",
            "offline": True,
            "engine": engine_status(),
            "knowledge": self.kb.summary(),
            "imports": {
                "count": len(imported),
                "repositories": [record.to_dict() for record in imported],
            },
        }


STATIC_FILES: Dict[str, Tuple[str, str]] = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "application/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}


class Phase2Handler(BaseHTTPRequestHandler):
    state: AppState
    verbose = False

    # ------------------------------------------------------------------
    # HTTP methods
    # ------------------------------------------------------------------
    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self._cors_headers()
        self.end_headers()

    def do_GET(self) -> None:
        split = urlsplit(self.path)
        path = split.path
        query = parse_qs(split.query)
        if path in STATIC_FILES:
            filename, content_type = STATIC_FILES[path]
            self._send_static(filename, content_type)
            return
        if path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return
        if path == "/api/phase2/health":
            self._send_json(200, self.state.health())
            return
        if path == "/api/phase2/kb/summary":
            payload = self.state.kb.summary()
            payload["engine"] = engine_status()
            payload["imported_repositories"] = [
                record.to_dict() for record in self.state.repositories.list_repositories()
            ]
            self._send_json(200, payload)
            return
        if path == "/api/phase2/kb/facts":
            self._send_json(
                200,
                {
                    "facts": [fact.to_dict() for fact in self.state.kb.facts],
                    "count": len(self.state.kb.facts),
                },
            )
            return
        if path == "/api/phase2/kb/rules":
            self._send_json(
                200,
                {
                    "rules": [rule.to_dict() for rule in self.state.kb.rules],
                    "count": len(self.state.kb.rules),
                },
            )
            return
        if path == "/api/phase2/repositories":
            records = self.state.repositories.list_repositories()
            self._send_json(
                200,
                {
                    "repositories": [record.to_dict() for record in records],
                    "count": len(records),
                },
            )
            return
        if path == "/api/phase2/repositories/detail":
            repo_id = (query.get("repo_id") or [""])[0]
            record = self.state.repositories.get_repository(repo_id)
            if record is None:
                self._send_json(404, {"error": "Repository not found", "repo_id": repo_id})
                return
            payload = record.to_dict()
            files = self.state.repositories.store.files(repo_id)
            payload["files"] = [
                {
                    "path": row["path"],
                    "language": row["language"],
                    "size": row["size"],
                    "line_count": row["line_count"],
                }
                for row in files[:500]
            ]
            payload["file_count_shown"] = len(payload["files"])
            payload["dependencies"] = [
                {
                    "ecosystem": row["ecosystem"],
                    "name": row["name"],
                    "spec": row["spec"],
                    "source_file": row["source_file"],
                }
                for row in self.state.repositories.store.dependencies(repo_id)
            ]
            self._send_json(200, payload)
            return
        if path == "/api/phase2/imports":
            jobs = self.state.import_jobs.list_jobs()
            self._send_json(200, {"jobs": jobs, "count": len(jobs)})
            return
        if path.startswith("/api/phase2/imports/"):
            job_id = path.rsplit("/", 1)[-1]
            job = self.state.import_jobs.get(job_id)
            if job is None:
                self._send_json(404, {"error": "Import job not found", "job_id": job_id})
                return
            self._send_json(200, job)
            return
        self._send_json(404, {"error": "Not found", "path": path})

    def do_POST(self) -> None:
        path = urlsplit(self.path).path
        if path == "/api/phase2/chat":
            body = self._read_json()
            if body is None:
                return
            message = str(body.get("message", "")).strip()
            session_id = str(body.get("session_id") or uuid.uuid4())
            result = self.state.dialogue.handle(session_id, message)
            self._send_json(200, result)
            return
        if path == "/api/phase2/reset":
            body = self._read_json(allow_empty=True) or {}
            session_id = str(body.get("session_id") or uuid.uuid4())
            self._send_json(200, self.state.dialogue.reset(session_id))
            return
        if path == "/api/phase2/repositories/import":
            body = self._read_json()
            if body is None:
                return
            source_type = str(body.get("source_type") or "").strip()
            source = str(body.get("source") or "").strip()
            try:
                job = self.state.import_jobs.submit(source_type, source)
            except DuplicateRepositoryError as exc:
                self._send_json(409, {"error": str(exc), "reason": "duplicate"})
                return
            except RepositoryValidationError as exc:
                self._send_json(400, {"error": str(exc), "reason": "validation"})
                return
            except RepositoryError as exc:
                self._send_json(400, {"error": str(exc), "reason": "repository"})
                return
            except Exception as exc:  # Keep the server alive for unexpected input.
                self._send_json(500, {"error": f"Import could not start: {exc}"})
                return
            self._send_json(
                202,
                {
                    "job": job.to_dict(),
                    "poll": f"/api/phase2/imports/{job.id}",
                },
            )
            return
        self._send_json(404, {"error": "Not found", "path": path})

    def do_DELETE(self) -> None:
        split = urlsplit(self.path)
        path = split.path
        query = parse_qs(split.query)
        if path == "/api/phase2/repositories":
            repo_id = (query.get("repo_id") or [""])[0]
            if not repo_id:
                self._send_json(400, {"error": "repo_id is required"})
                return
            deleted = self.state.repositories.delete_repository(repo_id)
            if not deleted:
                self._send_json(404, {"error": "Repository not found", "repo_id": repo_id})
                return
            self._send_json(200, {"deleted": True, "repo_id": repo_id})
            return
        self._send_json(404, {"error": "Not found", "path": path})

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _read_json(self, allow_empty: bool = False) -> Optional[Dict[str, Any]]:
        length_text = self.headers.get("Content-Length", "0")
        try:
            length = int(length_text)
        except ValueError:
            self._send_json(400, {"error": "Invalid Content-Length"})
            return None
        if length > MAX_BODY_BYTES:
            self._send_json(413, {"error": "Request body too large"})
            return None
        if length == 0 and allow_empty:
            return {}
        raw = self.rfile.read(length) if length else b"{}"
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._send_json(400, {"error": "Body must be valid JSON"})
            return None
        if not isinstance(data, dict):
            self._send_json(400, {"error": "Body must be a JSON object"})
            return None
        return data

    def _send_json(self, status: int, payload: Dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._cors_headers()
        self.end_headers()
        try:
            self.wfile.write(body)
        except BrokenPipeError:
            pass

    def _send_static(self, filename: str, content_type: str) -> None:
        path = UI_DIR / filename
        if not path.is_file():
            self._send_json(404, {"error": "Static file not found", "file": filename})
            return
        body = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(body)
        except BrokenPipeError:
            pass

    def _cors_headers(self) -> None:
        # The Phase 2 page is served from the same origin. This permissive
        # header only makes local development easier if you later open the UI
        # from the Phase 1 Vite server.
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header(
            "Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS"
        )

    def log_message(self, fmt: str, *args: Any) -> None:
        if self.verbose:
            super().log_message(fmt, *args)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the RepoRAG Phase 2 assistant")
    parser.add_argument("--host", default=DEFAULT_HOST, help="Bind address (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="Port (default: 8001)")
    parser.add_argument("--verbose", action="store_true", help="Show HTTP request logs")
    args = parser.parse_args()

    state = AppState()
    Phase2Handler.state = state
    Phase2Handler.verbose = args.verbose

    server = ThreadingHTTPServer((args.host, args.port), Phase2Handler)
    server.daemon_threads = True
    server.allow_reuse_address = True

    print("RepoRAG Phase 2 — offline logic mode")
    print(f"URL: http://{args.host}:{args.port}")
    print(
        f"Knowledge: {len(state.kb.facts)} facts, {len(state.kb.rules)} rules | "
        f"engine ready: {engine_status()['ready']}"
    )
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        print("\nStopping Phase 2 server.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
