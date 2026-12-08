"""
SITESENSE - Grounded Cross-Site Operations Summariser (Feature 3.8)
Aggregates and summarises recurring compliance failures across facilities,
identifying worst-trending sites and top rule violations grounded strictly
in database queries rather than free generation.
"""

import os
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional
from dotenv import load_dotenv
import psycopg2
from psycopg2.extras import RealDictCursor

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
load_dotenv(PROJECT_ROOT / ".env")
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from agentic.tracing_bridge import trace_span


def summarize_inspection_records(
    inspections: List[Dict[str, Any]],
    findings: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """
    Compute strictly grounded cross-site compliance statistics, recurring rule
    failures, and chronological site failure trends from queried DB rows.
    """
    if not inspections:
        return {"success": False, "error": "No inspections found in database."}

    total_inspections = len(inspections)
    total_findings = len(findings)
    total_passed = sum(1 for f in findings if str(f.get("status", "")).lower() == "pass")
    total_failed = sum(1 for f in findings if str(f.get("status", "")).lower() == "fail")
    total_review = sum(1 for f in findings if str(f.get("status", "")).lower() == "review")

    # Recurring failing rules grounded strictly in failing finding rows
    rule_failure_counts: Dict[str, int] = {}
    for f in findings:
        if str(f.get("status", "")).lower() == "fail":
            rule_name = f.get("rule_name") or "Compliance Check"
            policy_ref = f.get("policy_ref") or "Site Standard"
            r_name = f"{rule_name} ({policy_ref})"
            rule_failure_counts[r_name] = rule_failure_counts.get(r_name, 0) + 1

    sorted_failing_rules = sorted(
        rule_failure_counts.items(), key=lambda x: (-x[1], x[0])
    )
    top_failing_rule = sorted_failing_rules[0][0] if sorted_failing_rules else "None"
    recurring_failures = [
        {"rule": rule_label, "violations": count}
        for rule_label, count in sorted_failing_rules
    ]

    # Map inspections chronologically per site so trend_delta reflects earlier vs recent window
    findings_by_insp: Dict[str, List[Dict[str, Any]]] = {}
    for f in findings:
        iid = str(f.get("inspection_id"))
        findings_by_insp.setdefault(iid, []).append(f)

    insp_by_site: Dict[str, List[Dict[str, Any]]] = {}
    for insp in inspections:
        s_name = insp.get("site_name") or "Unknown Site"
        insp_by_site.setdefault(s_name, []).append(insp)

    site_stats: Dict[str, Dict[str, Any]] = {}
    for s_name, s_insps in insp_by_site.items():
        # Order oldest -> newest so first half is earlier baseline and second half is recent
        ordered_insps = sorted(
            s_insps,
            key=lambda row: str(row.get("created_at") or ""),
        )
        site_findings: List[Dict[str, Any]] = []
        per_insp_rates: List[Optional[float]] = []
        for row in ordered_insps:
            row_findings = findings_by_insp.get(str(row.get("id")), [])
            site_findings.extend(row_findings)
            if row_findings:
                row_failed = sum(
                    1 for rf in row_findings if str(rf.get("status", "")).lower() == "fail"
                )
                per_insp_rates.append(row_failed / len(row_findings) * 100.0)

        s_total = len(site_findings)
        s_failed = sum(1 for sf in site_findings if str(sf.get("status", "")).lower() == "fail")
        s_passed = sum(1 for sf in site_findings if str(sf.get("status", "")).lower() == "pass")
        s_review = sum(1 for sf in site_findings if str(sf.get("status", "")).lower() == "review")
        failure_rate = round((s_failed / s_total * 100.0), 1) if s_total > 0 else 0.0

        valid_rates = [r for r in per_insp_rates if r is not None]
        if len(valid_rates) >= 2:
            mid = len(valid_rates) // 2
            earlier_rate = round(sum(valid_rates[:mid]) / len(valid_rates[:mid]), 1)
            recent_rate = round(sum(valid_rates[mid:]) / len(valid_rates[mid:]), 1)
            trend_delta = round(recent_rate - earlier_rate, 1)
        else:
            earlier_rate = failure_rate
            recent_rate = failure_rate
            trend_delta = 0.0

        trend_dir = (
            "worsening"
            if trend_delta > 0.0
            else ("improving" if trend_delta < 0.0 else "stable")
        )
        site_stats[s_name] = {
            "inspections": len(ordered_insps),
            "total": s_total,
            "failed": s_failed,
            "passed": s_passed,
            "review": s_review,
            "failure_rate_pct": failure_rate,
            "earlier_failure_rate_pct": earlier_rate,
            "recent_failure_rate_pct": recent_rate,
            "trend_delta_pct": trend_delta,
            "trend_direction": trend_dir,
        }

    # Sites trending worse sorted by highest positive worsening delta, then failure rate
    trending_worse_sites = [
        {
            "site_name": s_name,
            "trend_delta_pct": st["trend_delta_pct"],
            "earlier_failure_rate_pct": st["earlier_failure_rate_pct"],
            "recent_failure_rate_pct": st["recent_failure_rate_pct"],
            "failure_rate_pct": st["failure_rate_pct"],
            "failed": st["failed"],
            "total": st["total"],
        }
        for s_name, st in sorted(
            site_stats.items(),
            key=lambda kv: (-kv[1]["trend_delta_pct"], -kv[1]["failure_rate_pct"], kv[0]),
        )
        if st["trend_delta_pct"] > 0.0
    ]

    if trending_worse_sites:
        worst_site = trending_worse_sites[0]["site_name"]
    elif site_stats:
        worst_site = max(
            site_stats.items(),
            key=lambda kv: (kv[1]["failure_rate_pct"], kv[1]["failed"], kv[0]),
        )[0]
    else:
        worst_site = "None"

    overall_pass_rate = round((total_passed / total_findings * 100.0), 1) if total_findings > 0 else 100.0

    site_lines = "\n".join(
        [
            f"- **{site}**: {st['failed']} violations out of {st['total']} evaluated rules "
            f"({st['failure_rate_pct']}% breach rate; trend: {st['trend_direction']}, "
            f"{st['earlier_failure_rate_pct']}% -> {st['recent_failure_rate_pct']}%)"
            for site, st in site_stats.items()
        ]
    )
    rule_lines = (
        "\n".join([f"- {r}: {cnt} recurring violations" for r, cnt in sorted_failing_rules[:5]])
        if sorted_failing_rules
        else "- No active rule breaches recorded across evaluated sample."
    )
    worst_st = site_stats.get(worst_site, {})
    worst_trend_note = (
        f"Failure rate: {worst_st.get('failure_rate_pct', 0.0)}%, "
        f"trend: {worst_st.get('earlier_failure_rate_pct', 0.0)}% -> {worst_st.get('recent_failure_rate_pct', 0.0)}%"
    )

    summary_markdown = (
        "# SiteSense Cross-Site Operations Intelligence Summary\n"
        f"**Analyzed Period:** Latest {total_inspections} Inspections across {len(site_stats)} Active Facilities\n"
        f"**Overall Compliance Pass Rate:** {overall_pass_rate}% ({total_passed}/{total_findings} checks passed, {total_failed} failed)\n\n"
        "## 1. Facility Performance & Worst Trending Site\n"
        f"- **Highest Risk / Worst Trending Facility:** **{worst_site}** ({worst_trend_note})\n"
        f"{site_lines}\n\n"
        "## 2. Most Frequently Breached Safety Rules\n"
        f"- **Top Violating Standard:** **{top_failing_rule}** ({sorted_failing_rules[0][1] if sorted_failing_rules else 0} infractions recorded)\n"
        f"{rule_lines}\n\n"
        "## 3. Recommended Management Actions\n"
        f"1. Deploy targeted safety retraining at **{worst_site}**.\n"
        f"2. Audit contractor and operator compliance regarding **{top_failing_rule}**.\n"
        "3. Require worsening facilities to submit daily visual inspection logs."
    ).strip()

    return {
        "success": True,
        "inspections_analyzed": total_inspections,
        "total_checks": total_findings,
        "total_passed": total_passed,
        "total_failed": total_failed,
        "total_review": total_review,
        "overall_pass_rate": f"{overall_pass_rate}%",
        "worst_trending_site": worst_site,
        "top_failing_rule": top_failing_rule,
        "trending_worse_sites": trending_worse_sites,
        "recurring_failures": recurring_failures,
        "site_breakdown": site_stats,
        "rule_breakdown": rule_failure_counts,
        "summary_markdown": summary_markdown,
    }


def generate_cross_site_summary(
    limit_inspections: int = 20,
    site_ids: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Extract empirical figures across the latest `limit_inspections` inspections
    from Neon/PostgreSQL and return a strictly DB-grounded cross-site summary.
    """
    db_url = os.getenv("DATABASE_URL")
    if not db_url:
        return {"success": False, "error": "DATABASE_URL not set."}

    with trace_span(
        "genai",
        "genai.cross_site_summary",
        {"limit_inspections": limit_inspections},
    ) as span:
        conn = None
        cur = None
        try:
            conn = psycopg2.connect(db_url)
            cur = conn.cursor(cursor_factory=RealDictCursor)

            if site_ids:
                cur.execute(
                    """
                    SELECT i.inspection_id::text AS id, i.created_at, i.status,
                           s.site_id::text AS site_id, s.name AS site_name
                    FROM inspections i
                    JOIN sites s ON i.site_id = s.site_id
                    WHERE i.site_id::text = ANY(%s)
                    ORDER BY i.created_at DESC
                    LIMIT %s;
                    """,
                    (list(site_ids), int(limit_inspections)),
                )
            else:
                cur.execute(
                    """
                    SELECT i.inspection_id::text AS id, i.created_at, i.status,
                           s.site_id::text AS site_id, s.name AS site_name
                    FROM inspections i
                    JOIN sites s ON i.site_id = s.site_id
                    ORDER BY i.created_at DESC
                    LIMIT %s;
                    """,
                    (int(limit_inspections),),
                )
            inspections = [dict(row) for row in cur.fetchall()]
            if not inspections:
                return {"success": False, "error": "No inspections found in database."}

            inspection_ids = [str(i["id"]) for i in inspections]
            cur.execute(
                """
                SELECT f.findings_id::text AS id, f.inspection_id::text AS inspection_id,
                       f.status, r.rules_id::text AS rule_id,
                       COALESCE(r.rule_name, f.title, 'Compliance Check') AS rule_name,
                       COALESCE(r.policy_ref, 'Site Standard') AS policy_ref,
                       i.site_id::text AS site_id, s.name AS site_name
                FROM findings f
                LEFT JOIN rules r ON f.rule_id = r.rules_id
                JOIN inspections i ON f.inspection_id = i.inspection_id
                JOIN sites s ON i.site_id = s.site_id
                WHERE f.inspection_id::text = ANY(%s);
                """,
                (inspection_ids,),
            )
            findings = [dict(row) for row in cur.fetchall()]
            out = summarize_inspection_records(inspections, findings)
            if span is not None and out.get("success"):
                span.set_attribute("inspections_analyzed", out["inspections_analyzed"])
                span.set_attribute("total_checks", out["total_checks"])
                span.set_attribute("worst_trending_site", out["worst_trending_site"])
            return out
        finally:
            if cur is not None:
                cur.close()
            if conn is not None:
                conn.close()
