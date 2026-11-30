"""SiteSense Backend Application Package."""

import sys
from pathlib import Path

# Automatically inject backend, kashish_agent_integrated root, and repository root into sys.path
_app_dir = Path(__file__).resolve().parent
_backend_dir = _app_dir.parent
_project_dir = _backend_dir.parent
_repo_dir = _project_dir.parent

for _p in [str(_backend_dir), str(_project_dir), str(_repo_dir)]:
    if _p not in sys.path:
        sys.path.insert(0, _p)

__version__ = "1.0.0"
