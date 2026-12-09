"""
Conversation and persistent per-user / per-site memory for the SiteSense agent.

Supports two tiers:
1. Short-term session window for multi-turn chat dialogues (in-memory cache hydrated
   from PostgreSQL ``chat_messages`` across restarts, plus follow-up resolution).
2. Longer-term persistent PostgreSQL context:
   - Per-site memory (``site_memory`` table + recent ``inspections`` / ``findings`` / ``ticket`` summaries)
   - Per-user memory (``user_memory`` table + recent ``chat_analysis`` / discussed issues)
"""

import re
import uuid
from typing import Any, Dict, List, Optional
import psycopg2
from psycopg2.extras import RealDictCursor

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
)

_FOLLOWUP_MARKERS = (
    "last month",
    "this month",
    "last week",
    "this week",
    "yesterday",
    "previous",
    "prior",
    "that site",
    "this site",
    "that inspection",
    "that finding",
    "those ",
    "them",
    "their",
    "there",
    "the same",
)


class ConversationMemory:
    """Manages active session dialogues and persistent per-user / per-site context."""

    def __init__(self, max_turns: int = 10):
        self.max_turns = max_turns
        self.sessions: Dict[str, List[Dict[str, Any]]] = {}
        self._init_db_tables()

    @staticmethod
    def _pg_url() -> Optional[str]:
        db_url = get_db_url()
        if not db_url or str(db_url).strip().lower().startswith("sqlite"):
            return None
        return db_url

    def _init_db_tables(self) -> None:
        """Ensures persistent site_memory and user_memory tables exist in PostgreSQL."""
        db_url = self._pg_url()
        if not db_url:
            return
        conn = None
        cur = None
        try:
            conn = psycopg2.connect(db_url)
            conn.autocommit = True
            cur = conn.cursor()
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS site_memory (
                    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                    site_id UUID REFERENCES sites(site_id) ON DELETE CASCADE,
                    site_name VARCHAR(255),
                    key VARCHAR(100) NOT NULL,
                    value TEXT NOT NULL,
                    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
                    CONSTRAINT unique_site_key UNIQUE(site_id, key)
                );
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS user_memory (
                    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                    user_id UUID REFERENCES users(user_id) ON DELETE CASCADE,
                    key VARCHAR(100) NOT NULL,
                    value TEXT NOT NULL,
                    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
                    CONSTRAINT unique_user_key UNIQUE(user_id, key)
                );
                """
            )
        except Exception as err:
            print(f"[Memory] Failed to verify memory tables: {err}")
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
                ORDER BY created_at DESC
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
        """Builds a context-enriched query hint from the latest prior user turns for routing."""
        if not history:
            return question
        prior_users = [str(m.get("content") or "").strip() for m in history if m.get("role") == "user" and m.get("content")]
        if not prior_users:
            return question
        anchor = " | ".join(prior_users[-2:])[:320]
        return f"{anchor} | Follow-up: {question}"

    # --- Persistent per-site storage (PostgreSQL) ---

    def _resolve_site(self, cur: Any, site_identifier: Optional[str]) -> Dict[str, Optional[str]]:
        if not site_identifier:
            return {"site_id": None, "site_name": None}
        ident = str(site_identifier).strip()
        if not ident:
            return {"site_id": None, "site_name": None}
        cur.execute(
            """
            SELECT site_id::text AS site_id, name
            FROM sites
            WHERE site_id::text = %s OR name ILIKE %s
            ORDER BY CASE WHEN site_id::text = %s OR LOWER(name) = LOWER(%s) THEN 0 ELSE 1 END
            LIMIT 1;
            """,
            (ident, f"%{ident}%", ident, ident),
        )
        row = cur.fetchone()
        if row:
            site_id = row["site_id"] if isinstance(row, dict) else row[0]
            name = row["name"] if isinstance(row, dict) else row[1]
            return {"site_id": str(site_id), "site_name": str(name)}
        return {"site_id": None, "site_name": ident}

    def set_site_context(self, site_identifier: str, key: str, value: str) -> bool:
        """Stores or updates persistent key-value context for a facility."""
        db_url = self._pg_url()
        if not db_url or not site_identifier or not key:
            return False

        conn = None
        cur = None
        try:
            conn = psycopg2.connect(db_url)
            conn.autocommit = True
            cur = conn.cursor()
            resolved = self._resolve_site(cur, site_identifier)
            site_id = resolved["site_id"]
            site_name = resolved["site_name"] or str(site_identifier)

            if site_id:
                cur.execute(
                    """
                    INSERT INTO site_memory (site_id, site_name, key, value, updated_at)
                    VALUES (%s, %s, %s, %s, CURRENT_TIMESTAMP)
                    ON CONFLICT (site_id, key)
                    DO UPDATE SET value = EXCLUDED.value, site_name = EXCLUDED.site_name, updated_at = CURRENT_TIMESTAMP;
                    """,
                    (site_id, site_name, key[:100], value),
                )
            else:
                cur.execute(
                    """
                    UPDATE site_memory
                    SET value = %s, updated_at = CURRENT_TIMESTAMP
                    WHERE site_id IS NULL AND LOWER(site_name) = LOWER(%s) AND key = %s;
                    """,
                    (value, site_name, key[:100]),
                )
                if cur.rowcount == 0:
                    cur.execute(
                        """
                        INSERT INTO site_memory (site_id, site_name, key, value, updated_at)
                        VALUES (NULL, %s, %s, %s, CURRENT_TIMESTAMP);
                        """,
                        (site_name, key[:100], value),
                    )
            return True
        except Exception as err:
            print(f"[Memory] Could not persist site memory: {err}")
            return False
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

    def get_site_context(self, site_identifier: str) -> Dict[str, str]:
        """Returns all stored key-value attributes for a site."""
        db_url = self._pg_url()
        if not db_url or not site_identifier:
            return {}

        conn = None
        cur = None
        try:
            conn = psycopg2.connect(db_url)
            cur = conn.cursor(cursor_factory=RealDictCursor)
            cur.execute(
                """
                SELECT key, value FROM site_memory
                WHERE site_id::text = %s OR site_name ILIKE %s
                ORDER BY updated_at DESC;
                """,
                (str(site_identifier), f"%{site_identifier}%"),
            )
            rows = cur.fetchall() or []
            out: Dict[str, str] = {}
            for r in rows:
                k = r.get("key")
                if k and k not in out:
                    out[str(k)] = str(r.get("value") or "")
            return out
        except Exception as err:
            print(f"[Memory] Could not load site memory: {err}")
            return {}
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

    def get_site_long_term_summary(self, site_identifier: str) -> Dict[str, Any]:
        """Returns persisted site memory notes plus recent inspections & failed issues."""
        notes = self.get_site_context(site_identifier)
        summary: Dict[str, Any] = {
            "site_identifier": site_identifier,
            "site_id": None,
            "site_name": None,
            "notes": notes,
            "recent_inspections": [],
            "recent_failed_issues": [],
        }
        db_url = self._pg_url()
        if not db_url or not site_identifier:
            return summary

        conn = None
        cur = None
        try:
            conn = psycopg2.connect(db_url)
            cur = conn.cursor(cursor_factory=RealDictCursor)
            resolved = self._resolve_site(cur, site_identifier)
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
                    SELECT f.findings_id::text AS finding_id, r.name AS rule_name, f.severity, LEFT(COALESCE(f.description, ''), 160) AS description
                    FROM findings f
                    JOIN inspections i ON f.inspection_id = i.inspection_id
                    LEFT JOIN rules r ON f.rule_id = r.rules_id
                    WHERE i.site_id::text = %s AND LOWER(f.status) IN ('fail', 'failed', 'review')
                    ORDER BY f.created_at DESC
                    LIMIT 4;
                    """,
                    (resolved["site_id"],),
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

    # --- Persistent per-user storage (PostgreSQL) ---

    def set_user_context(self, user_id: str, key: str, value: str) -> bool:
        """Stores or updates persistent key-value context for a user across sessions/restarts."""
        db_url = self._pg_url()
        if not db_url or not user_id or not key:
            return False
        try:
            uid = str(uuid.UUID(str(user_id)))
        except Exception:
            return False

        conn = None
        cur = None
        try:
            conn = psycopg2.connect(db_url)
            conn.autocommit = True
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO user_memory (user_id, key, value, updated_at)
                VALUES (%s, %s, %s, CURRENT_TIMESTAMP)
                ON CONFLICT (user_id, key)
                DO UPDATE SET value = EXCLUDED.value, updated_at = CURRENT_TIMESTAMP;
                """,
                (uid, key[:100], value),
            )
            return True
        except Exception as err:
            print(f"[Memory] Could not persist user memory: {err}")
            return False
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

    def get_user_context(self, user_id: str) -> Dict[str, str]:
        """Returns persistent key-value memory stored for a user."""
        db_url = self._pg_url()
        if not db_url or not user_id:
            return {}
        try:
            uid = str(uuid.UUID(str(user_id)))
        except Exception:
            return {}

        conn = None
        cur = None
        try:
            conn = psycopg2.connect(db_url)
            cur = conn.cursor(cursor_factory=RealDictCursor)
            cur.execute(
                """
                SELECT key, value FROM user_memory
                WHERE user_id::text = %s
                ORDER BY updated_at DESC;
                """,
                (uid,),
            )
            return {str(r["key"]): str(r["value"]) for r in (cur.fetchall() or []) if r.get("key")}
        except Exception:
            return {}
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

    def get_user_long_term_summary(self, user_id: str) -> Dict[str, Any]:
        """Returns persistent user memory notes plus recent discussed issues from chat_analysis."""
        notes = self.get_user_context(user_id)
        out: Dict[str, Any] = {"notes": notes, "recent_discussions": [], "assigned_sites": []}
        db_url = self._pg_url()
        if not db_url or not user_id:
            return out
        try:
            uid = str(uuid.UUID(str(user_id)))
        except Exception:
            return out

        conn = None
        cur = None
        try:
            conn = psycopg2.connect(db_url)
            cur = conn.cursor(cursor_factory=RealDictCursor)
            cur.execute(
                """
                SELECT LEFT(summary, 180) AS summary, risk_level, updated_at
                FROM chat_analysis
                WHERE user_id::text = %s
                ORDER BY updated_at DESC
                LIMIT 3;
                """,
                (uid,),
            )
            out["recent_discussions"] = [dict(r) for r in (cur.fetchall() or [])]

            cur.execute(
                """
                SELECT s.site_id::text AS site_id, s.name
                FROM site_memberships sm
                JOIN sites s ON sm.site_id = s.site_id
                WHERE sm.user_id::text = %s
                LIMIT 5;
                """,
                (uid,),
            )
            out["assigned_sites"] = [dict(r) for r in (cur.fetchall() or [])]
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
        return out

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

    def build_memory_context_block(
        self,
        *,
        session_id: Optional[str] = None,
        user_id: Optional[str] = None,
        site_id: Optional[str] = None,
        question: str = "",
    ) -> str:
        """Builds a grounded prompt section with persistent per-user and per-site context."""
        sections: List[str] = []

        user_summary = self.get_user_long_term_summary(user_id) if user_id else {}
        if user_summary.get("notes") or user_summary.get("recent_discussions") or user_summary.get("assigned_sites"):
            u_lines: List[str] = []
            if user_summary.get("assigned_sites"):
                sites_str = ", ".join(s.get("name") or s.get("site_id", "") for s in user_summary["assigned_sites"])
                u_lines.append(f"- User assigned sites: {sites_str}")
            for k, v in list((user_summary.get("notes") or {}).items())[:4]:
                u_lines.append(f"- User memory [{k}]: {v}")
            for disc in (user_summary.get("recent_discussions") or [])[:2]:
                u_lines.append(f"- Prior discussion ({disc.get('risk_level', 'info')}): {disc.get('summary', '')}")
            if u_lines:
                sections.append("Per-User Long-Term Context:\n" + "\n".join(u_lines))

        # Resolve target site from explicit site_id, current question, prior session turns, or user's last_active_site
        target_site = site_id or self._extract_site_reference(question)
        if not target_site and session_id:
            for m in reversed(self.sessions.get(session_id, [])):
                found_site = self._extract_site_reference(str(m.get("content") or ""))
                if found_site:
                    target_site = found_site
                    break
        if not target_site and user_summary.get("notes", {}).get("last_active_site"):
            target_site = user_summary["notes"]["last_active_site"]

        if target_site:
            site_summary = self.get_site_long_term_summary(target_site)
            s_lines: List[str] = []
            site_label = site_summary.get("site_name") or target_site
            if site_summary.get("notes"):
                for k, v in list(site_summary["notes"].items())[:5]:
                    s_lines.append(f"- Site note [{k}]: {v}")
            for insp in (site_summary.get("recent_inspections") or [])[:3]:
                s_lines.append(
                    f"- Recent inspection ({insp.get('status', 'unknown')}): {insp.get('summary') or insp.get('id')}"
                )
            for issue in (site_summary.get("recent_failed_issues") or [])[:3]:
                s_lines.append(
                    f"- Open/failed finding [{issue.get('rule_name') or 'Rule'}, {issue.get('severity', 'medium')}]: {issue.get('description', '')}"
                )
            if s_lines:
                sections.append(f"Per-Site Long-Term Context ({site_label}):\n" + "\n".join(s_lines))

        if not sections:
            return ""
        return (
            "Persistent Operational Memory Context (use when resolving references, recent inspections, or prior issues; "
            "still run fresh tools for live counts/reports):\n" + "\n\n".join(sections)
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
        """Persists short-term turn plus extracted per-user / per-site context across restarts."""
        self.add_message(session_id, "user", question)
        self.add_message(session_id, "assistant", answer)

        q_clean = " ".join((question or "").split())[:220]
        a_clean = " ".join((answer or "").split())[:240]
        resolved_site = site_id or self._extract_site_reference(question) or self._extract_site_reference(answer)

        if user_id:
            if resolved_site:
                self.set_user_context(user_id, "last_active_site", resolved_site)
            if q_clean:
                self.set_user_context(user_id, "last_discussed_topic", f"Q: {q_clean} | A: {a_clean}")

        if resolved_site and q_clean:
            tools_used = ", ".join(
                str(t.get("tool") or "") for t in (tools_called or []) if isinstance(t, dict) and t.get("tool")
            )
            note = f"Discussed: {q_clean} -> {a_clean}"
            if tools_used:
                note = f"{note} [tools: {tools_used}]"
            self.set_site_context(resolved_site, "last_discussed_issue", note[:500])

    # Backward-compatible aliases
    set_site_memory = set_site_context
    get_all_site_memory = get_site_context


# Shared singleton instance
memory = ConversationMemory()

