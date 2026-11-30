"""SiteSense Backend Application Package."""

import sys
from pathlib import Path

# Ensure backend, kashish_agent_integrated, and repo root are on sys.path
_app_dir = Path(__file__).resolve().parent
_backend_dir = _app_dir.parent
_parent_dir = _backend_dir.parent
_root_dir = _parent_dir.parent if _parent_dir.name == "kashish_agent_integrated" else _parent_dir

for _p in (_backend_dir, _parent_dir, _root_dir):
    _ps = str(_p)
    if _ps not in sys.path:
        sys.path.insert(0, _ps)

__version__ = "1.0.0"
