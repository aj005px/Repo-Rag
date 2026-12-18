"""Test configuration for Phase 2.

Adds the repository root to ``sys.path`` so ``import phase2`` works when tests
are run from inside ``phase2/tests`` or from the repository root.
"""

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
