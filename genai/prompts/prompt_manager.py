"""
SITESENSE - Centralized Prompt Management & Versioning System (Feature 3.9)
Loads all GenAI, Vision-QA, Extraction, and Agentic prompts from versioned files
under `genai/prompts/`, eliminating inline prompt strings.

Provides:
  - Version resolution (`DEFAULT_VERSIONS` or `PROMPT_VERSION_<NAME>` env override)
  - Safe template rendering (`render_prompt`) preserving JSON literal braces
  - Audit metadata (`get_prompt_metadata`: version, file path, sha256, latest git commit)
"""

import hashlib
import os
from pathlib import Path
import re
import subprocess
from typing import Any, Dict, List, Optional

PROMPTS_DIR = Path(__file__).resolve().parent

DEFAULT_VERSIONS: Dict[str, str] = {
    "agent_system": "v1.0",
    "agent_synthesis": "v1.0",
    "grounded_qa": "v1.0",
    "grounded_qa_user": "v1.0",
    "ollama_grounded_qa": "v1.0",
    "ollama_grounded_qa_user": "v1.0",
    "document_extraction": "v1.0",
    "query_router": "v1.0",
    "multimodal_vqa": "v1.0",
    "multimodal_chat_policy": "v1.0",
    "multimodal_chat_visual": "v1.0",
    "role_field": "v1.0",
    "role_reviewer": "v1.0",
    "role_supervisor": "v1.0",
    "role_manager": "v1.0",
    "role_admin": "v1.0",
    "session_summary": "v1.0",
    "user_long_term_memory": "v1.0",
}

ROLE_PROMPT_MAP: Dict[str, str] = {
    "field": "role_field",
    "employee": "role_field",
    "reviewer": "role_reviewer",
    "supervisor": "role_supervisor",
    "manager": "role_manager",
    "admin": "role_admin",
    "super_admin": "role_admin",
}

_VERSION_SORT_RE = re.compile(r"v(\d+)(?:\.(\d+))?", re.IGNORECASE)


def _version_sort_key(ver: str) -> tuple:
    m = _VERSION_SORT_RE.fullmatch(ver.strip())
    if not m:
        return (0, 0, ver)
    return (int(m.group(1)), int(m.group(2) or 0), ver)


class PromptManager:
    """Central prompt registry for SiteSense GenAI and Agentic modules."""

    @staticmethod
    def resolve_version(prompt_name: str, version: Optional[str] = None) -> str:
        """Resolve version using explicit arg -> PROMPT_VERSION_<NAME> env -> DEFAULT_VERSIONS."""
        if version:
            return version
        env_key = f"PROMPT_VERSION_{prompt_name.upper()}"
        env_val = os.getenv(env_key, "").strip()
        if env_val:
            return env_val
        return DEFAULT_VERSIONS.get(prompt_name, "v1.0")

    @classmethod
    def get_prompt_path(cls, prompt_name: str, version: Optional[str] = None) -> Path:
        ver = cls.resolve_version(prompt_name, version=version)
        filename = f"{prompt_name}_{ver}.txt"
        return PROMPTS_DIR / filename

    @classmethod
    def get_prompt(cls, prompt_name: str, version: Optional[str] = None) -> str:
        """Load raw prompt template from its versioned `.txt` file."""
        file_path = cls.get_prompt_path(prompt_name, version=version)
        if not file_path.exists():
            raise FileNotFoundError(
                f"Prompt file '{file_path.name}' not found in {PROMPTS_DIR}. "
                "Every prompt must be defined as a versioned file."
            )
        return file_path.read_text(encoding="utf-8").strip()

    @classmethod
    def render_prompt(
        cls,
        prompt_name: str,
        version: Optional[str] = None,
        **variables: Any,
    ) -> str:
        """Load a versioned prompt and substitute `{key}` tokens safely without touching JSON braces."""
        template = cls.get_prompt(prompt_name, version=version)
        for key, value in variables.items():
            template = template.replace(f"{{{key}}}", str(value))
        return template

    @staticmethod
    def list_versions(prompt_name: str) -> List[str]:
        """List all available versions on disk for `prompt_name`, sorted ascending."""
        versions = []
        prefix = f"{prompt_name}_"
        for p in PROMPTS_DIR.glob(f"{prefix}v*.txt"):
            ver = p.stem[len(prefix):]
            versions.append(ver)
        return sorted(set(versions), key=_version_sort_key)

    @classmethod
    def list_prompts(cls) -> Dict[str, str]:
        """List every prompt present in `genai/prompts/` with its active version."""
        discovered = set(DEFAULT_VERSIONS.keys())
        for p in PROMPTS_DIR.glob("*_v*.txt"):
            stem = p.stem
            parts = stem.rsplit("_v", 1)
            if len(parts) == 2:
                discovered.add(parts[0])

        active: Dict[str, str] = {}
        for name in sorted(discovered):
            ver = cls.resolve_version(name)
            path = PROMPTS_DIR / f"{name}_{ver}.txt"
            if path.exists():
                active[name] = ver
            else:
                avail = cls.list_versions(name)
                if avail:
                    active[name] = avail[-1]
        return active

    @classmethod
    def get_role_prompt(cls, user_role: Optional[str], version: Optional[str] = None) -> str:
        """Load the concise, capability-aligned prompt guidance for the caller's role."""
        normalized = (user_role or "field").strip().lower()
        prompt_name = ROLE_PROMPT_MAP.get(normalized, "role_field")
        return cls.get_prompt(prompt_name, version=version)

    @classmethod
    def get_prompt_metadata(cls, prompt_name: str, version: Optional[str] = None) -> Dict[str, Any]:
        """Return version, relative path, sha256 digest, and latest git commit for traceability."""
        ver = cls.resolve_version(prompt_name, version=version)
        file_path = cls.get_prompt_path(prompt_name, version=ver)
        text = cls.get_prompt(prompt_name, version=ver)
        repo_root = PROMPTS_DIR.parents[1]
        rel_path = file_path.relative_to(repo_root).as_posix()
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]

        git_commit = None
        try:
            out = subprocess.check_output(
                ["git", "-C", str(repo_root), "log", "-n", "1", "--format=%h %ci %s", "--", rel_path],
                text=True,
                stderr=subprocess.DEVNULL,
            ).strip()
            if out:
                git_commit = out
        except Exception:
            git_commit = None

        return {
            "prompt_name": prompt_name,
            "version": ver,
            "file_path": rel_path,
            "sha256_prefix": digest,
            "char_count": len(text),
            "available_versions": cls.list_versions(prompt_name),
            "git_commit": git_commit,
        }


prompt_manager = PromptManager()
