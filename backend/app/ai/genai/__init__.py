"""Shim: `app.ai.genai` aliases the real top-level `genai` package (repo root)."""

import sys
from pathlib import Path

_repo_root = Path(__file__).resolve().parents[4]
if str(_repo_root) not in sys.path:
    sys.path.insert(0, str(_repo_root))

import genai as _real_pkg

sys.modules[__name__] = _real_pkg
