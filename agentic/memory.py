"""
Conversation and persistent site inspection context memory for the SiteSense agent.

Supports two tiers:
1. Short-term session window for multi-turn chat dialogues (in-memory cache hydrated
   from PostgreSQL ``chat_messages`` across restarts, plus follow-up resolution).
2. Live PostgreSQL site context derived directly from ``sites``, ``inspections``, and
   ``findings`` tables.
"""

import re
import uuid
from typing import Any, Dict, List, Optional, Tuple
import psycopg2
from psycopg2.extras import RealDictCursor

from agentic.toon import (
    ensure_long_term_summary_prefix,
    ensure_short_term_summary_prefix,
    summarize_session_with_toon,
)
from agentic.tools.query_database import get_db_url

_FOLLOWUP_STARTERS = (
    "and ",
    "what about",
    "how about",
    "also ",
    "what if",
    "same for",
    "same thing",
    "tell me more",
    "more details",
    "elaborate",
    "why ",
    "why?",
    "how so",
    "which ones",
    "who ",
    "when ",
    "only ",
    "filter ",
    "break down",
    "breakdown",
    "compare ",
    "excluding ",
    "except ",
)

_FOLLOWUP_MARKERS = (
    "last month",
    "this month",
    "previous month",
    "prior month",
    "last week",
    "this week",
    "last quarter",
    "yesterday",
    "previous",
    "prior",
    "earlier",
    "that site",
    "this site",
    "same site",
    "that inspection",
    "that finding",
    "those ",
    "these ",
    "them",
    "their",
    "there",
    "the same",
    "any update",
)


class ConversationMemory:
    """Manages active session dialogue context and inspection-backed site context."""

    def __init__(self, max_turns: int = 10):
        self.max_turns = max_turns
        self.sessions: Dict[str, List[Dict[str, Any]]] = {}

    @staticmethod
    def _pg_url() -> Optional[str]:
        db_url = get_db_url()
        if not db_url or str(db_url).strip().lower().startswith("sqlite"):
            return None
        return db_url

    # --- Short-term in-session history ---

    def _trim_session(self, session_id: str) -> None:
        max_messages = self.max_turns * 2
        if len(self.sessions.get(session_id, [])) > max_messages:
            self.sessions[session_id] = self.sessions[session_id][-max_messages:]

    def add_message(self, session_id: str, role: str, content: str) -> None:
        """Appends a new turn message to the short-term session buffer."""
        if not session_id or not content:
            return
        if session_id not in self.sessions:
            self.sessions[session_id] = []
        self.sessions[session_id].append({"role": role, "content": content})
        self._trim_session(session_id)

    def hydrate_session(self, session_id: str, messages: List[Dict[str, Any]]) -> None:
        """Populates session history from persisted DB chat messages when needed."""
        if not session_id:
            return
        cleaned = [
            {"role": str(m.get("role") or "user"), "content": str(m.get("content") or "")}
            for m in (messages or [])
            if m.get("content")
        ]
        self.sessions[session_id] = cleaned
        self._trim_session(session_id)

    def _load_session_from_db(self, session_id: str) -> List[Dict[str, Any]]:
        """Loads persisted session turns from PostgreSQL chat_messages after a restart."""
        try:
            uuid.UUID(str(session_id))
        except Exception:
            return []

        db_url = self._pg_url()
        if not db_url:
            return []

        conn = None
        cur = None
        try:
            conn = psycopg2.connect(db_url)
            cur = conn.cursor(cursor_factory=RealDictCursor)
            cur.execute(
                """
                SELECT user_message, assistant_response
                FROM chat_messages
                WHERE session_id::text = %s
                ORDER BY COALESCE(started_at, completed_at) DESC NULLS LAST, serial_no DESC
                LIMIT %s;
                """,
                (str(session_id), self.max_turns),
            )
            rows = list(reversed(cur.fetchall() or []))
            loaded: List[Dict[str, Any]] = []
            for r in rows:
                u_msg = str(r.get("user_message") or "").strip()
                a_msg = str(r.get("assistant_response") or "").strip()
                if u_msg:
                    loaded.append({"role": "user", "content": u_msg})
                if a_msg:
                    loaded.append({"role": "assistant", "content": a_msg})
            return loaded
        except Exception:
            return []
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

    def get_history(self, session_id: str) -> List[Dict[str, Any]]:
        """Returns shallow copy of session history, hydrating from DB if cleared/restarted."""
        if session_id not in self.sessions:
            loaded = self._load_session_from_db(session_id)
            if loaded:
                self.sessions[session_id] = loaded
                self._trim_session(session_id)
        return list(self.sessions.get(session_id, []))

    def clear_session(self, session_id: str) -> None:
        """Clears temporary in-memory conversation buffer for a given session."""
        self.sessions.pop(session_id, None)

    # --- Follow-up detection & contextual resolution ---

    @staticmethod
    def is_followup_question(question: str, history: List[Dict[str, Any]]) -> bool:
        """Detects whether a question depends on earlier turns in the conversation."""
        if not history:
            return False
        q = (question or "").strip().lower()
        if not q:
            return False
        if any(q.startswith(prefix) for prefix in _FOLLOWUP_STARTERS):
            return True
        if any(marker in q for marker in _FOLLOWUP_MARKERS):
            return True
        words = q.split()
        if len(words) <= 6 and any(pron in words for pron in ("it", "its", "they", "them", "those", "that", "one", "ones")):
            return True
        return False

    @staticmethod
    def resolve_followup_hint(question: str, history: List[Dict[str, Any]]) -> str:
        """Builds a context-enriched query hint from prior user & assistant turns for routing and tool use."""
        if not history:
            return question
        prior_users = [str(m.get("content") or "").strip() for m in history if m.get("role") == "user" and m.get("content")]
        if not prior_users:
            return question
        anchor = " | ".join(prior_users[-2:])[:320]
        prior_assistants = [str(m.get("content") or "").strip() for m in history if m.get("role") == "assistant" and m.get("content")]
        if prior_assistants:
            last_reply = " ".join(prior_assistants[-1].split())[:180]
            return f"Prior question(s): {anchor} | Prior answer focus: {last_reply} | Follow-up: {question}"
        return f"Prior question(s): {anchor} | Follow-up: {question}"

    # --- Persistent per-site storage (PostgreSQL) ---

    def _resolve_site(
        self,
        cur: Any,
        site_identifier: Optional[str],
        company_id: Optional[str] = None,
    ) -> Dict[str, Optional[str]]:
        if not site_identifier:
            return {"site_id": None, "site_name": None}
        ident = str(site_identifier).strip()
        if not ident:
            return {"site_id": None, "site_name": None}

        resolved_company_id = company_id
        allowed_site_ids: Optional[List[str]] = None
        try:
            from agentic.security import get_tool_context

            ctx = get_tool_context()
            if ctx is not None and not ctx.is_super_admin:
                if resolved_company_id is None and ctx.company_id:
                    resolved_company_id = str(ctx.company_id)
                if not ctx.all_sites:
                    allowed_site_ids = sorted(ctx.site_ids)
        except Exception:
            pass

        if allowed_site_ids is not None and not allowed_site_ids:
            return {"site_id": None, "site_name": None}

        sql = """
            SELECT site_id::text AS site_id, name
            FROM sites
            WHERE (site_id::text = %s OR name ILIKE %s)
        """
        params: List[Any] = [ident, f"%{ident}%"]
        if resolved_company_id:
            sql += " AND company_id::text = %s"
            params.append(str(resolved_company_id))
        if allowed_site_ids is not None:
            sql += " AND site_id::text = ANY(%s)"
            params.append(allowed_site_ids)
        sql += """
            ORDER BY CASE WHEN site_id::text = %s OR LOWER(name) = LOWER(%s) THEN 0 ELSE 1 END
            LIMIT 1;
        """
        params.extend([ident, ident])
        cur.execute(sql, tuple(params))
        row = cur.fetchone()
        if row:
            site_id = row["site_id"] if isinstance(row, dict) else row[0]
            name = row["name"] if isinstance(row, dict) else row[1]
            return {"site_id": str(site_id), "site_name": str(name)}
        return {"site_id": None, "site_name": ident}

    def _match_site_in_text(
        self,
        cur: Any,
        text: str,
        company_id: Optional[str] = None,
    ) -> Optional[Dict[str, Optional[str]]]:
        """Match any authorized site name directly inside free text (e.g. 'Urban Rise', 'German Warehouse Site')."""
        lowered = " ".join((text or "").lower().split())
        if not lowered:
            return None

        resolved_company_id = company_id
        allowed_site_ids: Optional[List[str]] = None
        is_super = False
        try:
            from agentic.security import get_tool_context

            ctx = get_tool_context()
            if ctx is not None:
                is_super = ctx.is_super_admin
                if not is_super:
                    if resolved_company_id is None and ctx.company_id:
                        resolved_company_id = str(ctx.company_id)
                    if not ctx.all_sites:
                        allowed_site_ids = sorted(ctx.site_ids)
        except Exception:
            pass

        if allowed_site_ids is not None and not allowed_site_ids:
            return None

        sql = "SELECT site_id::text AS site_id, name FROM sites WHERE COALESCE(is_active, true) = true"
        params: List[Any] = []
        if resolved_company_id and not is_super:
            sql += " AND company_id::text = %s"
            params.append(str(resolved_company_id))
        if allowed_site_ids is not None:
            sql += " AND site_id::text = ANY(%s)"
            params.append(allowed_site_ids)
        cur.execute(sql, tuple(params))
        rows = cur.fetchall() or []
        best: Optional[Dict[str, Optional[str]]] = None
        best_len = 0
        for row in rows:
            sid = row["site_id"] if isinstance(row, dict) else row[0]
            name = row["name"] if isinstance(row, dict) else row[1]
            norm_name = " ".join(str(name or "").lower().split())
            if len(norm_name) >= 3 and norm_name in lowered and len(norm_name) > best_len:
                best = {"site_id": str(sid), "site_name": str(name)}
                best_len = len(norm_name)
        return best

    def get_site_long_term_summary(
        self,
        site_identifier: Optional[str] = None,
        *,
        exclude_session_id: Optional[str] = None,
        user_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Returns recent inspections, failed issues, and previously discussed site issues from PostgreSQL."""
        summary: Dict[str, Any] = {
            "site_identifier": site_identifier,
            "site_id": None,
            "site_name": None,
            "recent_inspections": [],
            "recent_failed_issues": [],
            "discussed_issues": [],
        }
        db_url = self._pg_url()
        if not db_url:
            return summary

        conn = None
        cur = None
        try:
            conn = psycopg2.connect(db_url)
            cur = conn.cursor(cursor_factory=RealDictCursor)
            resolved = self._resolve_site(cur, site_identifier) if site_identifier else {"site_id": None, "site_name": None}
            summary["site_id"] = resolved["site_id"]
            summary["site_name"] = resolved["site_name"]

            if resolved["site_id"]:
                cur.execute(
                    """
                    SELECT inspection_id::text AS id, status, created_at, LEFT(COALESCE(summary, ''), 160) AS summary
                    FROM inspections
                    WHERE site_id::text = %s
                    ORDER BY created_at DESC
                    LIMIT 3;
                    """,
                    (resolved["site_id"],),
                )
                summary["recent_inspections"] = [dict(r) for r in (cur.fetchall() or [])]

                cur.execute(
                    """
                    SELECT f.findings_id::text AS finding_id,
                           COALESCE(r.rule_name, f.title, 'Compliance Check') AS rule_name,
                           f.severity,
                           LEFT(COALESCE(NULLIF(f.description, ''), f.title, ''), 160) AS description
                    FROM findings f
                    LEFT JOIN inspections i ON f.inspection_id = i.inspection_id
                    LEFT JOIN rules r ON f.rule_id = r.rules_id
                    WHERE (f.site_id::text = %s OR i.site_id::text = %s)
                      AND LOWER(f.status) IN ('fail', 'failed', 'review')
                    ORDER BY f.created_at DESC
                    LIMIT 4;
                    """,
                    (resolved["site_id"], resolved["site_id"]),
                )
                summary["recent_failed_issues"] = [dict(r) for r in (cur.fetchall() or [])]

                try:
                    discuss_params: List[Any] = [resolved["site_id"], resolved["site_id"]]
                    discuss_sql = """
                        SELECT cm.user_message,
                               LEFT(COALESCE(cm.assistant_response, ''), 160) AS assistant_summary,
                               cm.started_at
                        FROM chat_messages cm
                        LEFT JOIN chat_sessions cs ON cm.session_id = cs.session_id
                        WHERE (cm.site_id::text = %s OR cs.site_id::text = %s)
                          AND COALESCE(cs.is_active, true) = true
                          AND cm.user_message IS NOT NULL
                    """
                    if exclude_session_id:
                        discuss_sql += " AND (cm.session_id IS NULL OR cm.session_id::text <> %s)"
                        discuss_params.append(str(exclude_session_id))
                    try:
                        from agentic.security import get_tool_context

                        ctx = get_tool_context()
                        if ctx is not None and not ctx.is_super_admin:
                            if ctx.company_id:
                                discuss_sql += (
                                    " AND cm.user_id IN ("
                                    "SELECT user_id FROM users WHERE company_id::text = %s"
                                    ")"
                                )
                                discuss_params.append(str(ctx.company_id))
                            elif user_id or ctx.user_id:
                                discuss_sql += " AND cm.user_id::text = %s"
                                discuss_params.append(str(user_id or ctx.user_id))
                    except Exception:
                        pass
                    discuss_sql += " ORDER BY COALESCE(cm.started_at, cm.completed_at) DESC NULLS LAST, cm.serial_no DESC LIMIT 3;"
                    cur.execute(discuss_sql, tuple(discuss_params))
                    summary["discussed_issues"] = [dict(r) for r in (cur.fetchall() or [])]
                except Exception:
                    summary["discussed_issues"] = []
            elif site_identifier is None:
                # Company-wide inspection & failed-finding overview when no single site is specified
                try:
                    from agentic.security import get_tool_context

                    ctx = get_tool_context()
                except Exception:
                    ctx = None
                company_id = str(ctx.company_id) if (ctx is not None and ctx.company_id and not ctx.is_super_admin) else None
                allowed_site_ids = sorted(ctx.site_ids) if (ctx is not None and not ctx.is_super_admin and not ctx.all_sites) else None
                if allowed_site_ids is not None and not allowed_site_ids:
                    return summary
                if company_id or (ctx is not None and ctx.is_super_admin):
                    where_parts: List[str] = []
                    q_params: List[Any] = []
                    if company_id:
                        where_parts.append("s.company_id::text = %s")
                        q_params.append(company_id)
                    if allowed_site_ids is not None:
                        where_parts.append("s.site_id::text = ANY(%s)")
                        q_params.append(allowed_site_ids)
                    where_sql = f"WHERE {' AND '.join(where_parts)}" if where_parts else ""

                    cur.execute(
                        f"""
                        SELECT i.inspection_id::text AS id, i.status, i.created_at,
                               CONCAT(s.name, ': ', LEFT(COALESCE(i.summary, 'Inspection run'), 130)) AS summary
                        FROM inspections i
                        JOIN sites s ON i.site_id = s.site_id
                        {where_sql}
                        ORDER BY i.created_at DESC
                        LIMIT 3;
                        """,
                        tuple(q_params),
                    )
                    summary["recent_inspections"] = [dict(r) for r in (cur.fetchall() or [])]

                    cur.execute(
                        f"""
                        SELECT f.findings_id::text AS finding_id,
                               COALESCE(r.rule_name, f.title, 'Compliance Check') AS rule_name,
                               f.severity,
                               CONCAT(s.name, ': ', LEFT(COALESCE(NULLIF(f.description, ''), f.title, ''), 130)) AS description
                        FROM findings f
                        LEFT JOIN inspections i ON f.inspection_id = i.inspection_id
                        JOIN sites s ON COALESCE(f.site_id, i.site_id) = s.site_id
                        LEFT JOIN rules r ON f.rule_id = r.rules_id
                        {where_sql + (' AND ' if where_sql else 'WHERE ')}LOWER(f.status) IN ('fail', 'failed', 'review')
                        ORDER BY f.created_at DESC
                        LIMIT 4;
                        """,
                        tuple(q_params),
                    )
                    summary["recent_failed_issues"] = [dict(r) for r in (cur.fetchall() or [])]
        except Exception:
            pass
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
        return summary

    # --- Combined Context Injection & Turn Extraction ---

    @staticmethod
    def _extract_site_reference(text: str) -> Optional[str]:
        if not text:
            return None
        match = re.search(
            r"\b(Site\s+\d+(?:\s*-\s*[A-Za-z0-9\s]+)?|"
            r"[A-Z][A-Za-z0-9]*(?:\s+[A-Z][A-Za-z0-9]*){0,2}\s+(?:Warehouse|Depot|Plant|Hub|Facility|Center)|"
            r"Apex\s+Central)\b",
            text,
        )
        if match:
            return match.group(1).strip()
        return None

    def get_user_long_term_memory(
        self,
        user_id: Optional[str],
        limit: int = 4,
        *,
        query: str = "",
        company_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Load consolidated 5-session user_summary rows via recency + pgvector semantic recall."""
        if not user_id:
            return []
        try:
            uuid.UUID(str(user_id))
        except Exception:
            return []

        db_url = self._pg_url()
        if not db_url:
            return []

        conn = None
        cur = None
        try:
            conn = psycopg2.connect(db_url)
            cur = conn.cursor(cursor_factory=RealDictCursor)
            cur.execute(
                """
                SELECT column_name
                FROM information_schema.columns
                WHERE table_schema = 'public' AND table_name = 'chat_analysis';
                """
            )
            avail_cols = {r["column_name"] for r in (cur.fetchall() or [])}
            has_fact_cols = {
                "company_id",
                "site_ids",
                "hazard_classes",
                "unresolved_topics",
                "user_facts",
            }.issubset(avail_cols)

            company_clause = ""
            params: List[Any] = [str(user_id)]
            if has_fact_cols and company_id:
                company_clause = " AND (company_id IS NULL OR company_id::text = %s)"
                params.append(str(company_id))

            if has_fact_cols:
                cur.execute(
                    f"""
                    SELECT batch_index, session_ids, session_count, user_summary,
                           risk_level, safety_action, site_ids,
                           hazard_classes, unresolved_topics, user_facts
                    FROM public.chat_analysis
                    WHERE user_id::text = %s
                      AND user_summary IS NOT NULL
                      AND TRIM(user_summary) <> ''{company_clause}
                    ORDER BY batch_index DESC, created_at DESC
                    LIMIT %s;
                    """,
                    (*params, max(int(limit) * 3, 12)),
                )
            else:
                cur.execute(
                    """
                    SELECT batch_index, session_count, user_summary, risk_level, safety_action
                    FROM public.chat_analysis
                    WHERE user_id::text = %s
                      AND user_summary IS NOT NULL
                      AND TRIM(user_summary) <> ''
                    ORDER BY batch_index DESC, created_at DESC
                    LIMIT %s;
                    """,
                    (*params, int(limit)),
                )
            recent_rows = [dict(r) for r in (cur.fetchall() or [])]

            if has_fact_cols and recent_rows:
                all_sids = list({
                    str(sid)
                    for r in recent_rows
                    for sid in (r.get("site_ids") or [])
                    if sid
                })
                site_name_map: Dict[str, str] = {}
                if all_sids:
                    cur.execute(
                        "SELECT site_id::text, name FROM public.sites WHERE site_id::text = ANY(%s);",
                        (all_sids,),
                    )
                    site_name_map = {str(sr["site_id"]): str(sr["name"]) for sr in (cur.fetchall() or []) if sr.get("name")}
                for r in recent_rows:
                    r["site_names"] = [
                        site_name_map[str(sid)]
                        for sid in (r.get("site_ids") or [])
                        if str(sid) in site_name_map
                    ]

            if has_fact_cols and query and query.strip() and len(recent_rows) > int(limit):
                q_tokens = {tok for tok in re.findall(r"[a-z0-9]{3,}", query.lower())}
                if q_tokens:
                    def _score_row(r: Dict[str, Any]) -> Tuple[int, int]:
                        haystack_parts = [
                            str(r.get("user_summary") or ""),
                            " ".join(str(x) for x in (r.get("site_names") or [])),
                            " ".join(str(x) for x in (r.get("hazard_classes") or [])),
                            " ".join(str(x) for x in (r.get("unresolved_topics") or [])),
                            str(r.get("user_facts") or ""),
                        ]
                        hay = " ".join(haystack_parts).lower()
                        hits = sum(1 for tok in q_tokens if tok in hay)
                        return (hits, int(r.get("batch_index") or 0))

                    top_recent = recent_rows[:2]
                    seen_b = {r.get("batch_index") for r in top_recent}
                    remaining = sorted(
                        [r for r in recent_rows[2:] if r.get("batch_index") not in seen_b],
                        key=_score_row,
                        reverse=True,
                    )
                    return (top_recent + remaining)[: int(limit)]

            return recent_rows[: int(limit)]
        except Exception:
            return []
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

    @staticmethod
    def _use_per_turn_llm_summary() -> bool:
        try:
            from app.config.settings import get_settings

            return bool(getattr(get_settings(), "TOON_PER_TURN_LLM_SUMMARY", False))
        except Exception:
            return False

    def get_previous_session_summary(
        self, user_id: Optional[str], current_session_id: Optional[str]
    ) -> Optional[Dict[str, str]]:
        """Load the user's latest previous active session summary when starting a new session."""
        if not user_id:
            return None
        try:
            uuid.UUID(str(user_id))
        except Exception:
            return None

        db_url = self._pg_url()
        if not db_url:
            return None

        conn = None
        cur = None
        try:
            conn = psycopg2.connect(db_url)
            cur = conn.cursor(cursor_factory=RealDictCursor)
            cur.execute(
                """
                SELECT cs.session_id::text AS id, cs.title, cs.summary
                FROM public.chat_sessions cs
                WHERE cs.user_id::text = %s
                  AND cs.is_active = true
                  AND (%s IS NULL OR cs.session_id::text <> %s)
                  AND EXISTS (
                      SELECT 1 FROM public.chat_messages cm
                      WHERE cm.session_id = cs.session_id
                  )
                ORDER BY cs.updated_at DESC, cs.created_at DESC
                LIMIT 1;
                """,
                (str(user_id), current_session_id, current_session_id),
            )
            prev_row = cur.fetchone()
            if not prev_row:
                return None

            summary_txt = str(prev_row.get("summary") or "").strip()
            if not summary_txt:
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
                    LIMIT 20;
                    """,
                    (str(prev_row["id"]),),
                )
                prev_turns = [dict(r) for r in (cur.fetchall() or [])]
                if prev_turns:
                    toon_res = summarize_session_with_toon(
                        prev_turns,
                        session_title=prev_row.get("title"),
                        use_llm=self._use_per_turn_llm_summary(),
                    )
                    summary_txt = str(toon_res.get("summary") or "").strip()

            if not summary_txt:
                return None
            return {
                "session_id": str(prev_row["id"]),
                "title": str(prev_row.get("title") or "Previous Session"),
                "summary": ensure_short_term_summary_prefix(summary_txt),
            }
        except Exception:
            return None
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

    @staticmethod
    def _history_to_turns(history: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        turns: List[Dict[str, Any]] = []
        current: Dict[str, Any] = {}
        for msg in history or []:
            role = str(msg.get("role") or "").lower()
            content = str(msg.get("content") or "").strip()
            if not content:
                continue
            if role == "user":
                if current:
                    turns.append(current)
                current = {"user_message": content, "assistant_response": ""}
            elif role == "assistant":
                if not current:
                    current = {"user_message": "", "assistant_response": content}
                else:
                    current["assistant_response"] = content
                turns.append(current)
                current = {}
        if current:
            turns.append(current)
        return turns

    def build_dual_memory_context(
        self,
        *,
        session_id: Optional[str] = None,
        user_id: Optional[str] = None,
        site_id: Optional[str] = None,
        question: str = "",
        session_history: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Assemble long_term_memory (chat_analysis) + short_term_memory (turns, new-session summary, TOON)."""
        history = (
            list(session_history)
            if session_history is not None
            else (self.get_history(session_id) if session_id else [])
        )

        # 1. Long-term user memory from chat_analysis (5-session user_summary batches)
        try:
            long_term_rows = self.get_user_long_term_memory(user_id, query=question)
        except TypeError:
            long_term_rows = self.get_user_long_term_memory(user_id)
        long_term_lines: List[str] = []
        for row in reversed(long_term_rows):
            summary_body = " ".join(str(row.get("user_summary") or "").split())
            if summary_body:
                normalized_long_term = ensure_long_term_summary_prefix(summary_body)[:520]
                batch_no = row.get("batch_index") or 1
                site_names = row.get("site_names") if isinstance(row.get("site_names"), list) else []
                hazards = row.get("hazard_classes") if isinstance(row.get("hazard_classes"), list) else []
                unresolved = row.get("unresolved_topics") if isinstance(row.get("unresolved_topics"), list) else []
                facts = row.get("user_facts") if isinstance(row.get("user_facts"), dict) else {}

                fact_bits: List[str] = []
                if site_names:
                    fact_bits.append("sites=" + ", ".join(str(s) for s in site_names[:3]))
                if hazards:
                    fact_bits.append("hazards=" + ", ".join(str(h) for h in hazards[:4]))
                if facts.get("preferred_language") and facts.get("preferred_language") != "en":
                    fact_bits.append(f"lang={facts['preferred_language']}")
                if facts.get("communication_style"):
                    fact_bits.append(f"style={facts['communication_style']}")
                if unresolved:
                    fact_bits.append("open=" + "; ".join(str(u)[:80] for u in unresolved[:2]))
                facts_suffix = f" [{' | '.join(fact_bits)}]" if fact_bits else ""
                long_term_lines.append(f"- Batch {batch_no} summary: {normalized_long_term}{facts_suffix}")
        long_term_block = ""
        if long_term_lines:
            long_term_block = (
                "Long-Term User Memory (adapt warmly to how the user chats, remember their prior interests, "
                "recurring sites, and preferences so replies feel friendly and continuous; still verify live facts with tools):\n"
                + "\n".join(long_term_lines)
            )

        # 2. Short-term memory: previous messages + prior session_summary if new session + TOON summary
        short_term_parts: List[str] = []
        prior_session_info: Optional[Dict[str, str]] = None
        toon_summary_text: Optional[str] = None
        if not history:
            prior_session_info = self.get_previous_session_summary(user_id, session_id)
            if prior_session_info:
                normalized_prior = ensure_short_term_summary_prefix(prior_session_info["summary"])[:480]
                short_term_parts.append(
                    f"- Previous session summary ({prior_session_info['title']}): "
                    f"{normalized_prior}"
                )
        else:
            turns = self._history_to_turns(history)
            if turns:
                toon_res = summarize_session_with_toon(
                    turns,
                    use_llm=self._use_per_turn_llm_summary(),
                )
                toon_summary_text = str(toon_res.get("summary") or "").strip() or None
                toon_payload = str(toon_res.get("toon") or "").strip()
                if toon_summary_text:
                    normalized_short = ensure_short_term_summary_prefix(toon_summary_text)[:480]
                    toon_summary_text = normalized_short
                    short_term_parts.append(f"- Current session summary (TOON): {normalized_short}")
                elif toon_payload:
                    short_term_parts.append(f"- Current session TOON context:\n{toon_payload[:500]}")

        short_term_block = ""
        if short_term_parts:
            short_term_block = "Short-Term Conversation Continuity:\n" + "\n".join(short_term_parts)

        site_context_block = self.build_memory_context_block(
            session_id=session_id,
            user_id=user_id,
            site_id=site_id,
            question=question,
        )

        combined_sections = [
            section
            for section in (long_term_block, short_term_block, site_context_block)
            if section
        ]
        combined_system_context = "\n\n".join(combined_sections)

        has_long_term = bool(long_term_rows)
        has_short_term = bool(history or prior_session_info or toon_summary_text or site_context_block)
        memory_used = has_long_term or has_short_term
        if has_long_term and has_short_term:
            memory_type: Optional[str] = "long_term_memory,short_term_memory"
        elif has_long_term:
            memory_type = "long_term_memory"
        elif has_short_term:
            memory_type = "short_term_memory"
        else:
            memory_type = None

        return {
            "memory_used": memory_used,
            "memory_type": memory_type,
            "has_long_term": has_long_term,
            "has_short_term": has_short_term,
            "long_term_block": long_term_block,
            "short_term_block": short_term_block,
            "site_context_block": site_context_block,
            "combined_system_context": combined_system_context,
            "toon_summary": toon_summary_text,
            "previous_session_summary": prior_session_info["summary"] if prior_session_info else None,
        }

    def build_memory_context_block(
        self,
        *,
        session_id: Optional[str] = None,
        user_id: Optional[str] = None,
        site_id: Optional[str] = None,
        question: str = "",
    ) -> str:
        """Build grounded context from current/prior session turns and live site/company inspection records."""
        history = self.get_history(session_id) if session_id else []
        target_site = site_id or self._extract_site_reference(question)
        if not target_site and history:
            for message in reversed(history):
                target_site = self._extract_site_reference(str(message.get("content") or ""))
                if target_site:
                    break

        if not target_site:
            db_url = self._pg_url()
            if db_url:
                conn = None
                cur = None
                try:
                    conn = psycopg2.connect(db_url)
                    cur = conn.cursor(cursor_factory=RealDictCursor)
                    matched = self._match_site_in_text(cur, question)
                    if not matched and history:
                        for message in reversed(history):
                            matched = self._match_site_in_text(cur, str(message.get("content") or ""))
                            if matched:
                                break
                    if matched and matched.get("site_id"):
                        target_site = matched["site_id"]
                except Exception:
                    pass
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

        site_summary = self.get_site_long_term_summary(
            target_site,
            exclude_session_id=session_id,
            user_id=user_id,
        )
        lines: List[str] = []
        for inspection in (site_summary.get("recent_inspections") or [])[:3]:
            lines.append(
                f"- Recent inspection ({inspection.get('status', 'unknown')}): "
                f"{inspection.get('summary') or inspection.get('id')}"
            )
        for issue in (site_summary.get("recent_failed_issues") or [])[:3]:
            lines.append(
                f"- Open/failed finding [{issue.get('rule_name') or 'Rule'}, "
                f"{issue.get('severity', 'medium')}]: {issue.get('description', '')}"
            )
        for discussed in (site_summary.get("discussed_issues") or [])[:3]:
            u_q = " ".join(str(discussed.get("user_message") or "").split())[:100]
            a_sum = " ".join(str(discussed.get("assistant_summary") or "").split())[:120]
            if u_q:
                snippet = f"{u_q} -> {a_sum}" if a_sum else u_q
                lines.append(f"- Previously discussed issue: {snippet}")
        if not lines:
            return ""
        site_label = site_summary.get("site_name") or target_site or "Accessible Company Sites"
        return (
            "Site Inspection Context (use when resolving references, recent inspections, or previously discussed issues; "
            "still run fresh tools for live counts/reports) for " + site_label + ":\n" + "\n".join(lines)
        )

    def record_turn_context(
        self,
        *,
        session_id: str,
        user_id: Optional[str],
        site_id: Optional[str],
        question: str,
        answer: str,
        tools_called: Optional[List[Dict[str, Any]]] = None,
    ) -> None:
        """Updates the short-term in-process session window."""
        self.add_message(session_id, "user", question)
        self.add_message(session_id, "assistant", answer)


# Shared singleton instance
memory = ConversationMemory()

