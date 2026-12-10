"""Shim: `app.ai.agentic` aliases the real top-level `agentic` package (repo root)."""

import sys
from pathlib import Path

_repo_root = Path(__file__).resolve().parents[4]
if str(_repo_root) not in sys.path:
    sys.path.insert(0, str(_repo_root))

import agentic as _real_pkg

sys.modules[__name__] = _real_pkg
