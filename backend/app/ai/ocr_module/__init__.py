"""Shim: `app.ai.ocr_module` aliases the real `ocr_module` package (repo root `src/`)."""

import sys
from pathlib import Path

_src_dir = Path(__file__).resolve().parents[4] / "src"
if str(_src_dir) not in sys.path:
    sys.path.insert(0, str(_src_dir))

import ocr_module as _real_pkg

sys.modules[__name__] = _real_pkg
