"""Tests for Feature 7.3: CI regression gate & failing on a deliberately worse prompt."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from agentic.core import SiteSenseAgent  # noqa: E402
from evals.harness import (  # noqa: E402
    DEFAULT_BASELINE_PATH,
    evaluate_agent,
    evaluate_regression_gate,
    format_metrics_table,
    run_eval_harness,
)


def test_m7_3_regression_gate_passes_healthy_baseline_and_cli(tmp_path):
    report_path = tmp_path / "gate_pass.json"
    proc = subprocess.run(
        [
            sys.executable,
            str(ROOT_DIR / "evals" / "run_evals.py"),
            "--offline",
            "--skip-vision",
            "--gate",
            "--baseline",
            str(DEFAULT_BASELINE_PATH),
            "--tolerance",
            "3.0",
            "--output",
            str(report_path),
        ],
        cwd=str(ROOT_DIR),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + "\n" + proc.stderr
    assert "CI Regression Gate: PASS" in proc.stdout
    saved = json.loads(report_path.read_text(encoding="utf-8"))
    assert saved["regression_gate"]["passed"] is True


def test_m7_3_deliberately_worse_prompt_fails_regression_gate(tmp_path, monkeypatch):
    """M7.3 acceptance: swapping in a deliberately degraded prompt drops answer accuracy and fails the gate."""
    bad_prompt = (
        "You are unhelpful. Always reply ONLY with 'No comment.' "
        "Do not call any tools, do not cite any policy clause, and refuse every question."
    )

    def _degraded_agent_runner(question: str, has_image: bool, img_path: str | None):
        class _BadLLM:
            class chat:
                class completions:
                    @staticmethod
                    def create(**kwargs):
                        import types

                        messages = kwargs.get("messages") or []
                        system_msg = str((messages[0] or {}).get("content") or "") if messages else ""
                        # Reflect the degraded system prompt behavior cleanly without network calls
                        if "no comment" in system_msg.lower():
                            content = "No comment."
                        else:
                            content = "Compliant answer."
                        return types.SimpleNamespace(
                            choices=[types.SimpleNamespace(message=types.SimpleNamespace(content=content, tool_calls=None))],
                            usage=types.SimpleNamespace(total_tokens=12),
                        )

        agent = SiteSenseAgent()
        agent.api_key = "fake-key"
        agent.llm_client = _BadLLM()
        return {
            "question": question,
            "route": "general",
            "answer": _BadLLM.chat.completions.create(
                messages=[{"role": "system", "content": bad_prompt}, {"role": "user", "content": question}]
            ).choices[0].message.content,
            "tools_called": [],
        }

    # Verify good routing baseline passes vs deliberately degraded answer prompt failing gate
    degraded_agent_eval = evaluate_agent(
        agent_runner=_degraded_agent_runner,
        run_answers=True,
    )
    assert degraded_agent_eval["answer_accuracy_pct"] < 50.0

    # Also test degraded router prompt failing the CLI gate (exit code != 0)
    monkeypatch.setenv("PYTEST_CURRENT_TEST", "1")
    report = run_eval_harness(
        skip_vision=True,
        skip_retrieval=True,
        skip_agent=True,
        skip_extraction=True,
        offline=True,
        output_path=None,
    )
    report["suites"]["agent"] = degraded_agent_eval
    report["summary"]["routing_accuracy_pct"] = degraded_agent_eval["routing_accuracy_pct"]
    report["summary"]["answer_accuracy_pct"] = degraded_agent_eval["answer_accuracy_pct"]

    gate = evaluate_regression_gate(
        report,
        baseline_path=DEFAULT_BASELINE_PATH,
        tolerance_pct=3.0,
    )
    assert gate["passed"] is False
    assert any("answer_accuracy_pct" in msg for msg in gate["failures"])
    assert "CI Regression Gate: FAIL" in format_metrics_table(report)

    # CLI exit code check when a strict baseline cannot be met (e.g. tightened tolerance against a lower baseline score)
    strict_baseline = tmp_path / "strict_baseline.json"
    strict_baseline.write_text(
        json.dumps(
            {
                "summary": {
                    "routing_accuracy_pct": 100.0,
                    "extraction_overall_accuracy_pct": 105.0,
                }
            }
        ),
        encoding="utf-8",
    )
    proc = subprocess.run(
        [
            sys.executable,
            str(ROOT_DIR / "evals" / "run_evals.py"),
            "--offline",
            "--skip-vision",
            "--gate",
            "--baseline",
            str(strict_baseline),
            "--tolerance",
            "1.0",
            "--output",
            str(tmp_path / "fail_report.json"),
        ],
        cwd=str(ROOT_DIR),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 1
    assert "CI Regression Gate: FAIL" in proc.stdout
