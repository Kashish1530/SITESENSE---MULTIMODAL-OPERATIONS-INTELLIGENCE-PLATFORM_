"""M8.1 Secrets and configuration management verification tests."""

from pathlib import Path
import re
import subprocess
import sys

import pytest
from pydantic import ValidationError

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

from app.config.settings import Settings, get_settings, reload_settings


SECRET_PATTERNS = [
    ("GROQ_KEY", re.compile(r"gsk_[A-Za-z0-9]{15,}")),
    ("OPENAI_KEY", re.compile(r"sk-(?:proj-)?[A-Za-z0-9_-]{20,}")),
    ("ANTHROPIC_KEY", re.compile(r"sk-ant-[A-Za-z0-9_-]{20,}")),
    ("GEMINI_KEY", re.compile(r"AIza[0-9A-Za-z_-]{25,}")),
    ("AWS_KEY", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("GITHUB_TOKEN", re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}")),
    ("NEON_HOST", re.compile(r"[a-z0-9-]+\.[a-z0-9-]+\.aws\.neon\.tech")),
    ("NEON_PASS", re.compile(r"npg_[A-Za-z0-9]{8,}")),
    ("PRIVATE_KEY_HEADER", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
    ("JWT_TOKEN", re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}")),
]


def test_git_history_contains_no_real_secrets():
    """Verify no API keys, private keys, tokens, or Neon DB credentials exist anywhere in git history."""
    commits = subprocess.check_output(
        ["git", "-C", str(REPO_ROOT), "rev-list", "--all"],
        text=True,
    ).splitlines()
    assert len(commits) > 0

    findings = []
    for rev in commits:
        diff = subprocess.check_output(
            ["git", "-C", str(REPO_ROOT), "show", "--no-textconv", "--pretty=format:", rev],
            text=True,
            errors="replace",
        )
        cur_file = None
        for line in diff.splitlines():
            if line.startswith("+++ b/"):
                cur_file = line[6:]
            elif line.startswith("+") and not line.startswith("+++"):
                for label, pattern in SECRET_PATTERNS:
                    for match in pattern.finditer(line):
                        val = match.group(0)
                        if any(
                            marker in val.lower()
                            for marker in (
                                "example",
                                "placeholder",
                                "your_",
                                "ep-xxx",
                                # Obvious synthetic guardrail fixtures, e.g.
                                # gsk_1234567890abcdef... in other test files.
                                "1234567890abcdef",
                                "1234567890",
                            )
                        ):
                            continue
                        findings.append((rev[:7], cur_file, label))

    assert findings == [], f"Potential secrets found in git history: {findings}"


def test_env_files_ignored_and_untracked():
    """Ensure live .env files are ignored by git and never tracked, while docs and template exist."""
    tracked_env = subprocess.check_output(
        ["git", "-C", str(REPO_ROOT), "ls-files", ".env", "backend/.env"],
        text=True,
    ).strip()
    assert tracked_env == "", f"Live .env files must never be tracked: {tracked_env}"

    gitignore_text = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
    assert ".env" in gitignore_text
    assert "backend/.env" in gitignore_text
    assert (REPO_ROOT / "backend" / ".env.example").exists()
    assert (REPO_ROOT / "docs" / "configuration.md").exists()


def test_settings_hides_secrets_in_repr_and_validates_production():
    """Sensitive fields are excluded from repr, and production rejects insecure dev defaults."""
    s = get_settings()
    rep = repr(s)
    assert "SECRET_KEY=" not in rep
    assert "GROQ_API_KEY=" not in rep
    assert "MINIO_SECRET_KEY=" not in rep

    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            ENVIRONMENT="production",
            SECRET_KEY="sitesense-development-secret-key-change-in-production-use",
            STORAGE_BACKEND="local",
        )

    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            ENVIRONMENT="production",
            SECRET_KEY="a-very-strong-random-production-secret-key-at-least-32-chars",
            STORAGE_BACKEND="minio",
            MINIO_ACCESS_KEY="minioadmin",
            MINIO_SECRET_KEY="minioadmin",
        )

    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            ENVIRONMENT="production",
            SECRET_KEY="a-very-strong-random-production-secret-key-at-least-32-chars",
            STORAGE_BACKEND="local",
        )

    prod_ok = Settings(
        _env_file=None,
        ENVIRONMENT="production",
        SECRET_KEY="a-very-strong-random-production-secret-key-at-least-32-chars",
        STORAGE_BACKEND="local",
        REDIS_URL="redis://redis:6379/0",
    )
    assert prod_ok.DEFAULT_DEMO_PASSWORD is None


def test_changing_thresholds_and_limits_requires_no_code_edit(monkeypatch):
    """Verify runtime env overrides change chunk sizes, vision, OCR, GenAI, and agent defaults cleanly."""
    try:
        monkeypatch.setenv("CHUNK_SIZE", "180")
        monkeypatch.setenv("CHUNK_OVERLAP", "20")
        monkeypatch.setenv("YOLO_CONFIDENCE_THRESHOLD", "0.42")
        monkeypatch.setenv("YOLO_IOU_THRESHOLD", "0.60")
        monkeypatch.setenv("RETRIEVAL_MIN_RERANK_SCORE", "-1.25")
        monkeypatch.setenv("RETRIEVAL_TOP_K", "8")
        monkeypatch.setenv("EXTRACTION_REVIEW_THRESHOLD", "0.91")
        monkeypatch.setenv("SEMANTIC_CACHE_THRESHOLD", "0.88")
        monkeypatch.setenv("AGENT_MAX_ITERATIONS", "6")
        monkeypatch.setenv("OCR_REVIEW_THRESHOLD", "0.82")
        monkeypatch.setenv("OCR_REJECT_THRESHOLD", "0.41")
        monkeypatch.setenv("DOCUMENT_RETENTION_DAYS", "45")

        updated = reload_settings()
        assert updated.CHUNK_SIZE == 180
        assert updated.DOCUMENT_RETENTION_DAYS == 45

        from genai.ingestion.chunker import split_text
        from genai.qa.grounded_qa import GroundedPolicyQA
        from genai.extraction.document_extractor import DocumentExtractor
        from genai.caching.cache_manager import SemanticCacheManager
        from agentic.core import SiteSenseAgent
        from app.schemas.detection import DetectionRunRequest
        from ocr_module.site_intelligence import SiteIntelligenceExtractor

        sample = " ".join(["Safety helmet compliance is mandatory across zones."] * 10)
        chunks = split_text(sample)
        assert len(chunks) >= 2
        assert all(len(c) <= 180 for c in chunks)

        qa = GroundedPolicyQA()
        assert qa.min_rerank_threshold == pytest.approx(-1.25)

        extractor = DocumentExtractor()
        assert extractor.review_threshold == pytest.approx(0.91)

        cache = SemanticCacheManager()
        assert cache.semantic_threshold == pytest.approx(0.88)

        agent = SiteSenseAgent()
        assert agent.max_iterations == 6

        req = DetectionRunRequest()
        assert req.confidence_threshold == pytest.approx(0.42)
        assert req.iou_threshold == pytest.approx(0.60)

        ocr_ext = SiteIntelligenceExtractor()
        assert ocr_ext.review_threshold == pytest.approx(0.82)
        assert ocr_ext.reject_threshold == pytest.approx(0.41)
    finally:
        monkeypatch.undo()
        reload_settings()
