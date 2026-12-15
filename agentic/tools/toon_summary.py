"""Agentic TOON session summarization tool for short-term memory."""

from __future__ import annotations

import os
import uuid
from typing import Any, Dict, List, Optional

import psycopg2
from psycopg2.extras import RealDictCursor

from agentic.security import authorization_error, get_tool_context
from agentic.toon import summarize_session_with_toon
from agentic.tools.query_database import get_db_url
from agentic.tools.registry import registry


def _fetch_session_turns_pg(session_id: str, ctx: Any = None) -> Dict[str, Any]:
    db_url = get_db_url()
    if not db_url or str(db_url).strip().lower().startswith("sqlite"):
        return {"title": None, "site_name": None, "turns": [], "authorized": True}
    try:
        uuid.UUID(str(session_id))
    except Exception:
        return {"title": None, "site_name": None, "turns": [], "authorized": True}

    conn = None
    cur = None
    try:
        conn = psycopg2.connect(db_url)
        cur = conn.cursor(cursor_factory=RealDictCursor)
        cur.execute(
            """
            SELECT cs.title, s.name AS site_name,
                   cs.user_id::text AS owner_user_id,
                   cs.site_id::text AS site_id,
                   COALESCE(s.company_id, u.company_id)::text AS owner_company_id
            FROM public.chat_sessions cs
            LEFT JOIN public.sites s ON cs.site_id = s.site_id
            LEFT JOIN public.users u ON cs.user_id = u.user_id
            WHERE cs.session_id::text = %s AND cs.is_active = true
            LIMIT 1
            """,
            (str(session_id),),
        )
        sess_row = cur.fetchone()
        if not sess_row:
            return {"title": None, "site_name": None, "turns": [], "authorized": False}
        if ctx is not None and ctx.role != "super_admin":
            owner_comp = sess_row.get("owner_company_id")
            if ctx.company_id:
                if owner_comp and str(owner_comp) != str(ctx.company_id):
                    return {"title": None, "site_name": None, "turns": [], "authorized": False}
                if not owner_comp and str(sess_row.get("owner_user_id") or "") != str(ctx.user_id):
                    return {"title": None, "site_name": None, "turns": [], "authorized": False}
            elif str(sess_row.get("owner_user_id") or "") != str(ctx.user_id):
                return {"title": None, "site_name": None, "turns": [], "authorized": False}

        cur.execute(
            """
            SELECT cm.user_message,
                   cm.assistant_response,
                   cm.route,
                   cm.risk_level,
                   COALESCE(
                       (
                           SELECT MAX(d.summary)
                           FROM public.detections d
                           WHERE d.message_id = cm.chat_message_id
                              OR (cm.attached_media_id IS NOT NULL AND d.media_id = cm.attached_media_id)
                       ),
                       (
                           SELECT m.metadata->>'detection_summary_text'
                           FROM public.media m
                           WHERE m.media_id = cm.attached_media_id
                           LIMIT 1
                       )
                   ) AS detection_summary
            FROM public.chat_messages cm
            WHERE cm.session_id::text = %s
            ORDER BY cm.started_at ASC, cm.serial_no ASC
            LIMIT 40
            """,
            (str(session_id),),
        )
        turns = [dict(r) for r in (cur.fetchall() or [])]
        return {
            "title": sess_row.get("title"),
            "site_name": sess_row.get("site_name"),
            "turns": turns,
            "authorized": True,
        }
    except Exception:
        return {"title": None, "site_name": None, "turns": [], "authorized": False}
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


def run_toon_session_summary(
    *,
    session_id: Optional[str] = None,
    turns: Optional[List[Dict[str, Any]]] = None,
    session_title: Optional[str] = None,
    site_name: Optional[str] = None,
    prior_session_summary: Optional[str] = None,
    persist: bool = False,
) -> Dict[str, Any]:
    """Encode current session turns in TOON and generate a concise session summary."""
    ctx = get_tool_context()
    fetched = _fetch_session_turns_pg(session_id, ctx=ctx) if session_id and turns is None else {"authorized": True}
    if not fetched.get("authorized", True):
        return {
            "success": False,
            "authorization_denied": True,
            "error": "Access denied: chat session is outside your company scope.",
            "session_id": session_id,
        }
    resolved_turns = turns if turns is not None else (fetched.get("turns") or [])
    resolved_title = session_title or fetched.get("title")
    resolved_site = site_name or fetched.get("site_name")

    result = summarize_session_with_toon(
        resolved_turns,
        session_title=resolved_title,
        site_name=resolved_site,
        prior_session_summary=prior_session_summary,
        groq_api_key=os.getenv("GROQ_API_KEY"),
    )
    result["session_id"] = session_id

    if persist and session_id and result.get("summary") and resolved_turns:
        db_url = get_db_url()
        if db_url and not str(db_url).strip().lower().startswith("sqlite"):
            try:
                with psycopg2.connect(db_url) as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            UPDATE public.chat_sessions
                            SET summary = %s, summary_status = 'completed'
                            WHERE session_id::text = %s
                            """,
                            (result["summary"], str(session_id)),
                        )
            except Exception:
                pass
    return result


@registry.register(
    name="summarize_session_toon",
    description=(
        "Generate a compact Token-Oriented Object Notation (TOON) summary for the current "
        "chat session's turns to support short-term memory continuity."
    ),
    parameters={
        "type": "object",
        "properties": {
            "session_id": {
                "type": "string",
                "description": "UUID of the current chat session to summarize.",
            },
            "session_title": {
                "type": "string",
                "description": "Optional session title label.",
            },
            "persist": {
                "type": "boolean",
                "description": "Whether to persist the generated summary to chat_sessions.summary.",
            },
        },
        "required": ["session_id"],
    },
)
def summarize_session_toon_tool(
    session_id: str,
    session_title: Optional[str] = None,
    persist: bool = False,
) -> Dict[str, Any]:
    """Registered TOON tool that builds a concise summary for the active session."""
    denial = authorization_error("summarize_session_toon", get_tool_context())
    if denial:
        return denial
    return run_toon_session_summary(
        session_id=session_id,
        session_title=session_title,
        persist=bool(persist),
    )
