"""
Remediation ticket tool with approval gate.

The agent proposes corrective maintenance tickets strictly in 'proposed' status
from failed/non-compliant findings. Tickets require explicit human manager/admin
sign-off in the UI (or approve_ticket) before activation, recording both approval
and approver.
"""

import json
from typing import Dict, Any, Optional
import psycopg2
from psycopg2.extras import RealDictCursor
from agentic.security import authorization_error, get_tool_context
from agentic.tools.registry import registry
from agentic.tools.query_database import get_db_url
from agentic.tracing_bridge import trace_span

_FAILED_FINDING_STATUSES = {"fail", "failed", "non_compliant", "non-compliant", "violation"}
_APPROVER_ROLES = {"admin", "manager", "supervisor"}
_VALID_PRIORITIES = {"low", "medium", "high", "critical"}


@registry.register(
    name="raise_ticket",
    description=(
        "Propose a maintenance or remediation ticket from a failed finding. "
        "The ticket is strictly held in 'proposed' status until a human manager/admin approves it in the UI."
    ),
    parameters={
        "type": "object",
        "properties": {
            "finding_id": {
                "type": "string",
                "description": "The UUID of the failed/non-compliant finding triggering the ticket.",
            },
            "description": {
                "type": "string",
                "description": "Details of the violation, required corrective action, and priority.",
            },
            "title": {
                "type": "string",
                "description": "Optional short summary title for the remediation ticket.",
            },
            "priority": {
                "type": "string",
                "enum": ["low", "medium", "high", "critical"],
                "description": "Optional remediation priority level (defaults to high/medium based on violation).",
            },
        },
        "required": ["finding_id", "description"],
    },
)
def raise_ticket(
    finding_id: str,
    description: str,
    title: Optional[str] = None,
    priority: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Agent tool: proposes a ticket from a failed finding.
    Strictly holds ticket in 'proposed' status (approved_by=NULL, approved_at=NULL)
    to enforce human-in-the-loop approval before activation.
    """
    ctx = get_tool_context()
    denial = authorization_error("raise_ticket", ctx)
    if denial:
        return denial

    db_url = get_db_url()
    if not db_url:
        return {"success": False, "error": "DATABASE_URL not configured."}

    if not finding_id or not str(finding_id).strip():
        return {"success": False, "error": "finding_id is required."}

    clean_title = (title or "").strip() or "Remediation Ticket"
    clean_priority = (priority or "").strip().lower()
    if clean_priority not in _VALID_PRIORITIES:
        desc_low = (description or "").lower()
        clean_priority = "high" if any(k in desc_low for k in ("critical", "high", "ppe", "fire", "exit", "blocked")) else "medium"

    with trace_span(
        "tool",
        "tool.raise_ticket",
        {"finding_id": str(finding_id), "priority": clean_priority},
    ) as span:
        conn = None
        cur = None
        try:
            conn = psycopg2.connect(db_url)
            conn.autocommit = True
            cur = conn.cursor(cursor_factory=RealDictCursor)

            # Check if finding exists, verify company & site scope, and verify failed / non-compliant status
            cur.execute(
                """
                SELECT f.findings_id AS id, f.inspection_id, f.status, f.rule_id, f.severity,
                       COALESCE(f.site_id, i.site_id) AS site_id,
                       s.company_id::text AS site_company_id
                FROM findings f
                LEFT JOIN inspections i ON f.inspection_id = i.inspection_id
                LEFT JOIN sites s ON COALESCE(f.site_id, i.site_id) = s.site_id
                WHERE f.findings_id::text = %s;
                """,
                (str(finding_id).strip(),),
            )
            finding = cur.fetchone()
            if not finding:
                return {"success": False, "error": f"Finding with ID '{finding_id}' not found."}

            finding_company_id = finding.get("site_company_id")
            if (
                ctx.company_id
                and ctx.role != "super_admin"
                and (not finding_company_id or str(finding_company_id).strip() != str(ctx.company_id).strip())
            ):
                return {
                    "success": False,
                    "authorization_denied": True,
                    "error": "Access denied: finding belongs to a company outside your authorized scope.",
                }

            if not ctx.can_access_site(finding.get("site_id"), site_company_id=finding_company_id):
                return {
                    "success": False,
                    "authorization_denied": True,
                    "error": "Access denied: finding belongs to a site outside your authorized scope.",
                }

            finding_status = str(finding.get("status") or "").strip().lower()
            if finding_status not in _FAILED_FINDING_STATUSES:
                return {
                    "success": False,
                    "error": (
                        f"Cannot propose ticket: finding '{finding_id}' has status '{finding_status}'. "
                        "Tickets can only be proposed from failed/non-compliant findings."
                    ),
                }

            # Insert ticket strictly in 'proposed' status with NULL approval fields (Human Approval Gate)
            cur.execute(
                """
                INSERT INTO ticket (findings_id, inspection_id, title, description, status, approved_by, approved_at, due_date)
                VALUES (%s, %s, %s, %s, 'proposed', NULL, NULL, CURRENT_TIMESTAMP + INTERVAL '7 days')
                RETURNING ticket_id AS id, findings_id AS finding_id, inspection_id, title, status, approved_by, approved_at, created_at;
                """,
                (str(finding["id"]), finding.get("inspection_id"), clean_title[:255], description),
            )
            ticket = cur.fetchone()
            ticket_id = str(ticket["id"])
            ticket_code = f"TCK-{ticket_id[:8].upper()}"

            # Best-effort audit log entry for AI ticket proposal
            try:
                cur.execute(
                    """
                    INSERT INTO audit_logs (action, entity_type, entity_id, details)
                    VALUES (%s, %s, %s::uuid, %s::jsonb);
                    """,
                    (
                        "propose_ticket",
                        "ticket",
                        ticket_id,
                        json.dumps({
                            "ticket_id": ticket_id,
                            "ticket_code": ticket_code,
                            "finding_id": str(ticket["finding_id"]),
                            "inspection_id": str(ticket.get("inspection_id")) if ticket.get("inspection_id") else None,
                            "title": ticket.get("title") or clean_title,
                            "priority": clean_priority,
                            "status": "proposed",
                            "proposed_by_agent": True,
                        }),
                    ),
                )
            except Exception:
                pass

            if span is not None:
                span.set_attribute("ticket_id", ticket_id)
                span.set_attribute("status", "proposed")
            return {
                "success": True,
                "ticket_id": ticket_id,
                "ticket_code": ticket_code,
                "finding_id": str(ticket["finding_id"]),
                "inspection_id": str(ticket["inspection_id"]) if ticket.get("inspection_id") else None,
                "title": ticket.get("title") or clean_title,
                "priority": clean_priority,
                "status": "proposed",
                "requires_approval": True,
                "proposed_by_agent": True,
                "approved_by": None,
                "approved_at": None,
                "approval_gate": (
                    "HELD: Ticket proposed by Agent. Awaiting manager review and explicit human approval "
                    "in the UI before activation."
                ),
                "description": description,
            }
        except Exception as e:
            if span is not None:
                span.set_attribute("error", str(e))
            return {"success": False, "error": str(e)}
        finally:
            if cur is not None:
                try:
                    cur.close()
                except Exception:
                    pass
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass


def approve_ticket(
    ticket_id: str,
    approver_user_id: str,
    approved: bool = True,
    resolution_notes: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Human-in-the-loop approval function:
    Transitions a proposed ticket to 'approved' (or 'rejected'), verifying approver role
    and recording both the decision and the human approver's user ID and timestamp.
    """
    db_url = get_db_url()
    if not db_url:
        return {"success": False, "error": "DATABASE_URL not configured."}

    new_status = "approved" if approved else "rejected"
    action_name = "approve_ticket" if approved else "reject_ticket"

    with trace_span(
        "tool",
        f"tool.{action_name}",
        {"ticket_id": str(ticket_id), "approver_user_id": str(approver_user_id)},
    ) as span:
        conn = None
        cur = None
        try:
            conn = psycopg2.connect(db_url)
            conn.autocommit = True
            cur = conn.cursor(cursor_factory=RealDictCursor)

            # Verify approver exists in users table and holds manager/admin/supervisor role
            cur.execute(
                "SELECT user_id AS id, TRIM(CONCAT_WS(' ', first_name, last_name)) AS name, role FROM users WHERE user_id::text = %s;",
                (str(approver_user_id),),
            )
            approver = cur.fetchone()
            if not approver:
                return {"success": False, "error": f"Approver with user ID '{approver_user_id}' does not exist."}

            approver_role = str(approver.get("role") or "").strip().lower()
            if approver_role not in _APPROVER_ROLES:
                return {
                    "success": False,
                    "error": f"User '{approver.get('name') or approver_user_id}' with role '{approver_role}' is not authorized to approve tickets.",
                }

            # Verify ticket exists and check current status
            cur.execute(
                "SELECT ticket_id AS id, findings_id AS finding_id, inspection_id, title, description, status FROM ticket WHERE ticket_id::text = %s;",
                (str(ticket_id),),
            )
            existing = cur.fetchone()
            if not existing:
                return {"success": False, "error": f"Ticket '{ticket_id}' not found."}

            prev_status = str(existing.get("status") or "").strip().lower()
            if prev_status not in ("proposed", "pending"):
                return {
                    "success": False,
                    "error": f"Ticket '{ticket_id}' is already '{prev_status}' and cannot be re-{new_status}.",
                }

            updated_desc = existing.get("description") or ""
            if resolution_notes:
                updated_desc = f"{updated_desc}\n[Manager Notes]: {resolution_notes}".strip()

            cur.execute(
                """
                UPDATE ticket
                SET status = %s,
                    approved_by = %s,
                    approved_at = CURRENT_TIMESTAMP,
                    updated_at = CURRENT_TIMESTAMP,
                    resolution_notes = COALESCE(%s, resolution_notes),
                    description = %s
                WHERE ticket_id::text = %s
                RETURNING ticket_id AS id, findings_id AS finding_id, inspection_id, title, status, approved_by, approved_at, resolution_notes, created_at;
                """,
                (new_status, str(approver["id"]), resolution_notes, updated_desc, str(ticket_id)),
            )
            updated = cur.fetchone()
            if not updated:
                return {"success": False, "error": f"Ticket '{ticket_id}' not found."}

            # Best-effort audit log recording both approval decision and approver
            try:
                cur.execute(
                    """
                    INSERT INTO audit_logs (action, entity_type, entity_id, user_id, details)
                    VALUES (%s, %s, %s::uuid, %s::uuid, %s::jsonb);
                    """,
                    (
                        action_name,
                        "ticket",
                        str(updated["id"]),
                        str(approver["id"]),
                        json.dumps({
                            "previous_status": prev_status,
                            "new_status": updated["status"],
                            "finding_id": str(updated["finding_id"]),
                            "inspection_id": str(updated["inspection_id"]) if updated.get("inspection_id") else None,
                            "title": updated.get("title"),
                            "approver_name": approver.get("name"),
                            "approver_role": approver_role,
                            "resolution_notes": resolution_notes,
                        }),
                    ),
                )
            except Exception:
                pass

            if span is not None:
                span.set_attribute("status", updated["status"])
            return {
                "success": True,
                "ticket_id": str(updated["id"]),
                "status": updated["status"],
                "approver_id": str(updated["approved_by"]),
                "approved_by": str(updated["approved_by"]),
                "approved_at": str(updated["approved_at"]),
                "approver_name": approver["name"],
                "approver_role": approver["role"],
                "resolution_notes": updated.get("resolution_notes"),
                "message": (
                    "Ticket successfully approved by authorized human manager."
                    if approved
                    else "Ticket rejected by authorized human manager."
                ),
            }
        except Exception as e:
            if span is not None:
                span.set_attribute("error", str(e))
            return {"success": False, "error": str(e)}
        finally:
            if cur is not None:
                try:
                    cur.close()
                except Exception:
                    pass
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
