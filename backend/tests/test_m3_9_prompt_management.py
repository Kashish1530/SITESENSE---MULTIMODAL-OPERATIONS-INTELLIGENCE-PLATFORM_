"""M3.9 Prompt management and git-tracked versioning tests."""

from pathlib import Path
import re
import subprocess
import sys

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from genai.prompts.prompt_manager import DEFAULT_VERSIONS, PROMPTS_DIR, PromptManager, prompt_manager


def test_all_registered_prompts_live_in_versioned_files():
    """Every registered prompt has a versioned `.txt` file and lists cleanly."""
    active = prompt_manager.list_prompts()
    for name, ver in DEFAULT_VERSIONS.items():
        assert name in active
        path = PROMPTS_DIR / f"{name}_{ver}.txt"
        assert path.exists(), f"Missing versioned prompt file: {path}"
        text = prompt_manager.get_prompt(name, ver)
        assert len(text) > 20
        assert ver in prompt_manager.list_versions(name)

    with pytest.raises(FileNotFoundError):
        prompt_manager.get_prompt("grounded_qa", "v99.9")


def test_modules_load_from_prompt_manager_with_no_inline_prompt_definitions():
    """Ensure runtime prompts match versioned files verbatim and no inline multiline prompt constants remain."""
    from agentic.core import AGENT_PROMPT
    from agentic.router import ROUTER_PROMPT
    from genai.extraction.document_extractor import DOCUMENT_EXTRACTION_PROMPT
    from genai.qa.prompt_templates import (
        GROUNDED_QA_SYSTEM_PROMPT,
        GROUNDED_QA_USER_TEMPLATE,
        SYSTEM_PROMPT,
    )

    assert AGENT_PROMPT == prompt_manager.get_prompt("agent_system")
    assert ROUTER_PROMPT == prompt_manager.get_prompt("query_router")
    assert DOCUMENT_EXTRACTION_PROMPT == prompt_manager.get_prompt("document_extraction")
    assert GROUNDED_QA_SYSTEM_PROMPT == prompt_manager.get_prompt("grounded_qa")
    assert GROUNDED_QA_USER_TEMPLATE == prompt_manager.get_prompt("grounded_qa_user")
    assert SYSTEM_PROMPT == prompt_manager.get_prompt("ollama_grounded_qa")

    inline_re = re.compile(r"^[A-Z0-9_]*(?:PROMPT|TEMPLATE)\s*=\s*(?:\"\"\"|''')", re.M)
    for folder in ("agentic", "genai", "backend/app/services"):
        for py_file in (REPO_ROOT / folder).rglob("*.py"):
            if "__pycache__" in py_file.parts or "evaluation" in py_file.parts:
                continue
            src = py_file.read_text(encoding="utf-8", errors="replace")
            matches = inline_re.findall(src)
            assert not matches, f"Inline multiline prompt string found in {py_file}: {matches}"


def test_prompt_rendering_version_override_and_git_diff_visibility(monkeypatch, tmp_path):
    """Verify safe variable rendering, env version switching, and git-tracked metadata/diffs."""
    rendered = prompt_manager.render_prompt(
        "grounded_qa_user",
        context="[Policy.pdf, Page 2]: Clear exits.",
        question="What is the rule?",
    )
    assert "[Policy.pdf, Page 2]: Clear exits." in rendered
    assert "What is the rule?" in rendered

    meta = prompt_manager.get_prompt_metadata("agent_system")
    assert meta["version"] == "v1.0"
    assert meta["file_path"] == "genai/prompts/agent_system_v1.0.txt"
    assert len(meta["sha256_prefix"]) == 16
    assert meta["git_commit"] is not None

    # Verify prompt files in genai/prompts are tracked or visible in `git status` / `git diff`
    git_tracked = subprocess.check_output(
        ["git", "-C", str(REPO_ROOT), "ls-files", "genai/prompts/agent_system_v1.0.txt"],
        text=True,
    ).strip()
    assert git_tracked == "genai/prompts/agent_system_v1.0.txt"

    # Verify version override via env var works cleanly
    test_v = PROMPTS_DIR / "_tmp_prompt_test_v1.1.txt"
    try:
        test_v.write_text("Test prompt v1.1 for {topic}", encoding="utf-8")
        monkeypatch.setenv("PROMPT_VERSION__TMP_PROMPT_TEST", "v1.1")
        assert PromptManager.resolve_version("_tmp_prompt_test") == "v1.1"
        assert (
            PromptManager.render_prompt("_tmp_prompt_test", topic="safety")
            == "Test prompt v1.1 for safety"
        )
    finally:
        test_v.unlink(missing_ok=True)


def test_role_specific_prompts_cover_all_roles_and_boundaries():
    """Verify every SiteSense role resolves a dedicated concise, boundary-aligned prompt."""
    field_p = prompt_manager.get_role_prompt("field")
    emp_p = prompt_manager.get_role_prompt("employee")
    rev_p = prompt_manager.get_role_prompt("reviewer")
    sup_p = prompt_manager.get_role_prompt("supervisor")
    mgr_p = prompt_manager.get_role_prompt("manager")
    adm_p = prompt_manager.get_role_prompt("admin")
    sup_adm_p = prompt_manager.get_role_prompt("super_admin")

    assert field_p == emp_p
    assert "FIELD INSPECTOR" in field_p
    assert "`search_policies`, `analyse_media` ONLY" in field_p
    assert "REVIEWER" in rev_p and "Review Queue" in rev_p
    assert "SUPERVISOR" in sup_p
    assert "MANAGER" in mgr_p and "Executive" in mgr_p
    assert adm_p == sup_adm_p and "ADMIN" in adm_p
    # Unknown role safely defaults to least-privilege field guidance
    assert prompt_manager.get_role_prompt("unknown_role") == field_p
