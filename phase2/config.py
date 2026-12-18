"""Small configuration values for Phase 2.

Everything here is local. There are no API keys, model names or third-party AI
services. Internet access is used only by ``git clone`` during a GitHub URL
import; every query after indexing reads the local SQLite database.
"""

from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
REPO_ROOT = BASE_DIR.parent
KNOWLEDGE_DIR = BASE_DIR / "knowledge"
UI_DIR = BASE_DIR / "ui"

# Imported repository metadata lives beside the existing Phase 1 database.
# We only add ``phase2_*`` tables, so the Phase 1 schema and rows are untouched.
DATA_DIR = REPO_ROOT / "data"
DATABASE_PATH = DATA_DIR / "reporag.db"

# Temporary clones/extractions are deleted after indexing. All query answers are
# served from SQLite, so repository queries keep working offline afterwards.
IMPORT_WORK_DIR = DATA_DIR / "phase2_imports"

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8001

# The browser UI only sends short chat messages. Keep the limit small so a
# potato PC cannot be forced to allocate a large request body.
MAX_BODY_BYTES = 64 * 1024

# Dynamic import is intentionally bounded so a single URL cannot exhaust the
# machine. These are conservative defaults for a low-resource demo PC.
GIT_CLONE_TIMEOUT_SECONDS = 120
MAX_REPO_FILES = 5000
MAX_REPO_BYTES = 100 * 1024 * 1024
MAX_INDEXED_FILES = 1000
MAX_TOTAL_INDEXED_BYTES = 8 * 1024 * 1024
MAX_FILE_BYTES = 256 * 1024
MAX_SYMBOLS = 5000
MAX_DEPENDENCIES = 1000
MAX_ZIP_FILES = 5000
MAX_ZIP_BYTES = 100 * 1024 * 1024

# Minimum TF-IDF cosine score before a question is treated as supported.
# Raise this value if you see false matches. Lower it if valid paraphrases
# are rejected.
INTENT_THRESHOLD = 0.34
