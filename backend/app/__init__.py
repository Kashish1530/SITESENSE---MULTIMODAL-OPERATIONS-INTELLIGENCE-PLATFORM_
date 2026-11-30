"""SiteSense Backend Application Package."""

import sys
from pathlib import Path

# Ensure backend and repo root are on sys.path
_app_dir = Path(__file__).resolve().parent
_backend_dir = _app_dir.parent
_root_dir = _backend_dir.parent

for _p in (_backend_dir, _root_dir):
    _ps = str(_p)
    if _ps not in sys.path:
        sys.path.insert(0, _ps)

__version__ = "1.0.0"
