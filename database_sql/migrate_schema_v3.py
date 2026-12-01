"""
SITESENSE - Database Schema Migration v3 (Full Neon Schema Alignment)
Idempotently aligns all Neon PostgreSQL tables with the unified specification while:
  1. Preserving all existing ORM/API columns and foreign keys.
  2. Keeping all Computer Vision data (detections, tracking_results, zone_configs, media) constant.
  3. Adding serial_no sequences, mirror IDs, missing tables (document, chat_analysis, ticket view),
     and backfilling rows cleanly.
  4. Installing BEFORE INSERT triggers so future API writes keep mirror columns & serial_no in sync.
"""

import json
import os
import re
import sys
import uuid
from pathlib import Path
import psycopg2
from psycopg2.extras import Json

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from agentic.tools.query_database import get_db_url


def ensure_serial_no(cur, table: str, order_sql: str = "created_at NULLS LAST, id") -> None:
    """Add serial_no column + sequence to a table, backfill missing values, and sync sequence."""
    seq = f"{table}_serial_no_seq"
    cur.execute(f"CREATE SEQUENCE IF NOT EXISTS {seq};")
    cur.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS serial_no INTEGER DEFAULT nextval('{seq}');")
    cur.execute(f"ALTER TABLE {table} ALTER COLUMN serial_no SET DEFAULT nextval('{seq}');")
    cur.execute(f"""
        WITH ranked AS (
            SELECT ctid, ROW_NUMBER() OVER (ORDER BY {order_sql}) AS rn
            FROM {table}
        )
        UPDATE {table} t
        SET serial_no = r.rn
        FROM ranked r
        WHERE t.ctid = r.ctid AND t.serial_no IS NULL;
    """)
    cur.execute(f"SELECT setval('{seq}', COALESCE((SELECT MAX(serial_no) FROM {table}), 0) + 1, false);")


def classify_citation_file_type(cite: dict) -> str:
    """Determine structured citation file_type for JSON metadata."""
    existing = cite.get("file_type")
    if existing:
        return str(existing)
    src = f"{cite.get('source_file', '')} {cite.get('clause', '')} {cite.get('title', '')}".lower()
    if src.startswith("shb-") or "handbook" in src:
        return "safety_handbook"
    if src.startswith("whp-") or "policy" in src or "sop" in src or "ohs" in src:
        return "company_policy"
    if any(ext in src for ext in (".jpg", ".jpeg", ".png", ".mp4", ".mov", "frame", "snapshot")):
        return "inspection_evidence"
    return "notes"


def run_migration() -> None:
    db_url = get_db_url()
    print("Connecting to Neon PostgreSQL...")
    conn = psycopg2.connect(db_url)
    conn.autocommit = True
    cur = conn.cursor()

    # -------------------------------------------------------------------------
    # 1. USERS, SITES, INSPECTIONS (verify v2 + backfill missing links)
    # -------------------------------------------------------------------------
    print("1/10 Verifying users, sites, inspections...")
    ensure_serial_no(cur, "users", "created_at NULLS LAST, id")
    cur.execute("""
        UPDATE users SET user_id = id WHERE user_id IS NULL;
        UPDATE users SET hashed_password = password_hash WHERE hashed_password IS NULL;
        UPDATE users SET is_valid = TRUE WHERE is_valid IS NULL;
        UPDATE users u
        SET site_id = sm.site_id
        FROM (
            SELECT DISTINCT ON (user_id) user_id, site_id
            FROM site_memberships
            ORDER BY user_id, created_at ASC
        ) sm
        WHERE u.id = sm.user_id AND u.site_id IS NULL;
        UPDATE users
        SET site_id = (SELECT id FROM sites ORDER BY created_at ASC LIMIT 1)
        WHERE site_id IS NULL AND EXISTS (SELECT 1 FROM sites);
    """)

    ensure_serial_no(cur, "sites", "created_at NULLS LAST, id")
    cur.execute("""
        UPDATE sites SET site_id = id WHERE site_id IS NULL;
        UPDATE sites SET is_active = COALESCE(active, TRUE) WHERE is_active IS NULL;
        UPDATE sites
        SET user_id = (SELECT id FROM users WHERE role = 'admin' ORDER BY created_at ASC LIMIT 1)
        WHERE user_id IS NULL;
    """)

    ensure_serial_no(cur, "inspections", "created_at NULLS LAST, id")
    cur.execute("""
        UPDATE inspections SET inspection_id = id WHERE inspection_id IS NULL;
        UPDATE inspections SET comments = 'Routine compliance verification audit.' WHERE comments IS NULL;
        UPDATE inspections SET updated_at = COALESCE(updated_at, created_at, CURRENT_TIMESTAMP);
        UPDATE inspections i
        SET pass_rate = COALESCE(
            i.pass_rate,
            CASE
                WHEN EXISTS (SELECT 1 FROM findings f WHERE f.inspection_id = i.id) THEN
                    ROUND(
                        100.0 * (
                            SELECT COUNT(*) FILTER (WHERE f.status IN ('pass', 'resolved', 'dismissed'))
                            FROM findings f WHERE f.inspection_id = i.id
                        )::numeric / NULLIF((SELECT COUNT(*) FROM findings f WHERE f.inspection_id = i.id), 0),
                        1
                    )::double precision
                ELSE 100.0
            END
        )
        WHERE i.pass_rate IS NULL;
    """)

    # -------------------------------------------------------------------------
    # 2. MEDIA (keep CV paths/metadata constant, add requested columns)
    # -------------------------------------------------------------------------
    print("2/10 Migrating media...")
    cur.execute("""
        ALTER TABLE media ADD COLUMN IF NOT EXISTS media_id UUID;
        ALTER TABLE media ADD COLUMN IF NOT EXISTS file_name VARCHAR(255);
        ALTER TABLE media ADD COLUMN IF NOT EXISTS file_path TEXT;
        ALTER TABLE media ADD COLUMN IF NOT EXISTS storage_key TEXT;
        ALTER TABLE media ADD COLUMN IF NOT EXISTS media_type VARCHAR(50);
        ALTER TABLE media ADD COLUMN IF NOT EXISTS file_size INTEGER;
        ALTER TABLE media ADD COLUMN IF NOT EXISTS uploaded_by UUID REFERENCES users(id) ON DELETE SET NULL;
    """)
    ensure_serial_no(cur, "media", "created_at NULLS LAST, id")
    cur.execute("""
        UPDATE media m
        SET media_id = COALESCE(m.media_id, m.id),
            file_name = COALESCE(m.file_name, NULLIF(m.filename, ''), NULLIF(regexp_replace(COALESCE(m.path, ''), '^.*/', ''), ''), 'media_file'),
            file_path = COALESCE(m.file_path, m.path),
            storage_key = COALESCE(m.storage_key, m.path),
            media_type = COALESCE(m.media_type, m.type),
            file_size = COALESCE(m.file_size, m.file_size_bytes, 0),
            uploaded_by = COALESCE(m.uploaded_by, i.user_id)
        FROM inspections i
        WHERE m.inspection_id = i.id;
        UPDATE media
        SET media_id = COALESCE(media_id, id),
            file_path = COALESCE(file_path, path),
            storage_key = COALESCE(storage_key, path),
            media_type = COALESCE(media_type, type),
            file_size = COALESCE(file_size, file_size_bytes, 0)
        WHERE media_id IS NULL;
    """)

    # -------------------------------------------------------------------------
    # 3. FINDINGS & TICKETS (+ ticket view)
    # -------------------------------------------------------------------------
    print("3/10 Migrating findings and tickets...")
    cur.execute("""
        ALTER TABLE findings ADD COLUMN IF NOT EXISTS findings_id UUID;
        ALTER TABLE findings ADD COLUMN IF NOT EXISTS title VARCHAR(255);
        ALTER TABLE findings ADD COLUMN IF NOT EXISTS description TEXT;
        ALTER TABLE findings ADD COLUMN IF NOT EXISTS media_id UUID REFERENCES media(id) ON DELETE SET NULL;
        ALTER TABLE findings ADD COLUMN IF NOT EXISTS evidence_reference JSONB;
        ALTER TABLE findings ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP;
    """)
    ensure_serial_no(cur, "findings", "created_at NULLS LAST, id")
    cur.execute("""
        UPDATE findings f
        SET findings_id = COALESCE(f.findings_id, f.id),
            description = COALESCE(f.description, f.reasoning, 'Automated safety compliance finding.'),
            evidence_reference = COALESCE(f.evidence_reference, f.evidence_ids),
            updated_at = COALESCE(f.updated_at, f.created_at, CURRENT_TIMESTAMP);

        UPDATE findings f
        SET title = COALESCE(
            NULLIF(f.title, ''),
            CASE
                WHEN r.name IS NOT NULL THEN r.name || ' (' || INITCAP(COALESCE(f.severity, 'medium')) || ')'
                ELSE 'Safety Compliance Finding (' || INITCAP(COALESCE(f.severity, 'medium')) || ')'
            END
        )
        FROM rules r
        WHERE f.rule_id = r.id AND (f.title IS NULL OR f.title = '');

        UPDATE findings
        SET title = 'Safety Compliance Finding (' || INITCAP(COALESCE(severity, 'medium')) || ')'
        WHERE title IS NULL OR title = '';

        -- Link media_id from detections referenced in evidence_ids[0] when UUID, else inspection's first media
        UPDATE findings f
        SET media_id = d.media_id
        FROM detections d
        WHERE f.media_id IS NULL
          AND jsonb_typeof(f.evidence_ids) = 'array'
          AND jsonb_array_length(f.evidence_ids) > 0
          AND (f.evidence_ids->>0) ~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
          AND d.id = (f.evidence_ids->>0)::uuid;

        UPDATE findings f
        SET media_id = (
            SELECT m.id FROM media m WHERE m.inspection_id = f.inspection_id ORDER BY m.created_at ASC LIMIT 1
        )
        WHERE f.media_id IS NULL;
    """)

    cur.execute("""
        ALTER TABLE tickets ADD COLUMN IF NOT EXISTS ticket_id UUID;
        ALTER TABLE tickets ADD COLUMN IF NOT EXISTS findings_id UUID;
        ALTER TABLE tickets ADD COLUMN IF NOT EXISTS assigned_to UUID REFERENCES users(id) ON DELETE SET NULL;
        ALTER TABLE tickets ADD COLUMN IF NOT EXISTS due_date TIMESTAMPTZ;
        ALTER TABLE tickets ADD COLUMN IF NOT EXISTS resolution_notes TEXT;
        ALTER TABLE tickets ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP;
    """)
    ensure_serial_no(cur, "tickets", "created_at NULLS LAST, id")
    cur.execute("""
        UPDATE tickets t
        SET ticket_id = COALESCE(t.ticket_id, t.id),
            findings_id = COALESCE(t.findings_id, t.finding_id),
            due_date = COALESCE(t.due_date, COALESCE(t.created_at, CURRENT_TIMESTAMP) + INTERVAL '7 days'),
            updated_at = COALESCE(t.updated_at, t.approved_at, t.created_at, CURRENT_TIMESTAMP),
            resolution_notes = COALESCE(
                t.resolution_notes,
                CASE
                    WHEN t.status = 'approved' THEN 'Approved for remediation by operations reviewer.'
                    WHEN t.status = 'resolved' THEN 'Remediation verified and ticket closed.'
                    WHEN t.status = 'rejected' THEN 'Dismissed after supervisor review.'
                    ELSE 'Pending human approval and remediation assignment.'
                END
            ),
            assigned_to = COALESCE(
                t.assigned_to,
                (SELECT s.user_id FROM inspections i JOIN sites s ON s.id = i.site_id WHERE i.id = t.inspection_id LIMIT 1),
                t.approved_by,
                t.created_by,
                (SELECT id FROM users WHERE role = 'manager' ORDER BY created_at ASC LIMIT 1)
            );

        CREATE OR REPLACE VIEW ticket AS
        SELECT
            serial_no,
            ticket_id,
            findings_id,
            inspection_id,
            title,
            description,
            status,
            created_by,
            assigned_to,
            due_date,
            approved_by,
            approved_at,
            resolution_notes,
            created_at,
            updated_at
        FROM tickets;
    """)

    # -------------------------------------------------------------------------
    # 4. DOCUMENT, POLICIES, DOCUMENT_CHUNKS, POLICY_CHUNKS, RULES
    # -------------------------------------------------------------------------
    print("4/10 Creating document table & aligning policies, chunks, rules...")
    cur.execute("CREATE SEQUENCE IF NOT EXISTS document_serial_no_seq;")
    cur.execute("""
        CREATE TABLE IF NOT EXISTS document (
            serial_no INTEGER DEFAULT nextval('document_serial_no_seq'),
            doc_id VARCHAR(100) PRIMARY KEY,
            site_id UUID REFERENCES sites(id) ON DELETE SET NULL,
            title VARCHAR(255) NOT NULL,
            source_file VARCHAR(512) NOT NULL,
            file_path VARCHAR(512),
            description TEXT,
            effective_date DATE DEFAULT '2026-01-01',
            created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
            deleted_at TIMESTAMPTZ
        );
    """)

    # Populate document from distinct document_chunks entries
    cur.execute("""
        SELECT DISTINCT document_id, document_type, source_file
        FROM document_chunks
        ORDER BY source_file;
    """)
    doc_rows = cur.fetchall()
    cur.execute("SELECT id FROM sites ORDER BY created_at ASC LIMIT 1;")
    default_site_row = cur.fetchone()
    default_site_id = default_site_row[0] if default_site_row else None

    for doc_id, doc_type, source_file in doc_rows:
        stem = os.path.splitext(source_file or doc_id)[0]
        readable_title = stem.replace("_", " ").strip()
        folder = "data/handbooks" if (doc_type or "").lower() == "handbook" else "data/policies"
        rel_path = f"{folder}/{source_file}"
        desc = f"Official SiteSense {doc_type or 'compliance'} document ({doc_id})."
        cur.execute("""
            INSERT INTO document (doc_id, site_id, title, source_file, file_path, description, effective_date)
            VALUES (%s, %s, %s, %s, %s, %s, '2026-01-01')
            ON CONFLICT (doc_id) DO UPDATE
            SET source_file = EXCLUDED.source_file,
                file_path = EXCLUDED.file_path,
                title = EXCLUDED.title;
        """, (doc_id, default_site_id, readable_title[:255], source_file, rel_path, desc))

    ensure_serial_no(cur, "document", "created_at NULLS LAST, doc_id")

    # Policies
    cur.execute("""
        ALTER TABLE policies ADD COLUMN IF NOT EXISTS policy_id UUID;
        ALTER TABLE policies ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP;
    """)
    ensure_serial_no(cur, "policies", "created_at NULLS LAST, id")
    cur.execute("""
        UPDATE policies
        SET policy_id = COALESCE(policy_id, id),
            updated_at = COALESCE(updated_at, created_at, CURRENT_TIMESTAMP),
            file_path = COALESCE(file_path, source_file),
            site_id = COALESCE(site_id, (SELECT id FROM sites ORDER BY created_at ASC LIMIT 1));
    """)

    # document_chunks
    cur.execute("""
        ALTER TABLE document_chunks ADD COLUMN IF NOT EXISTS doc_chunk_id UUID DEFAULT gen_random_uuid();
        ALTER TABLE document_chunks ADD COLUMN IF NOT EXISTS doc_id VARCHAR(100);
        ALTER TABLE document_chunks ADD COLUMN IF NOT EXISTS doc_index INTEGER;
        ALTER TABLE document_chunks ADD COLUMN IF NOT EXISTS retrieval_score DOUBLE PRECISION DEFAULT 1.0;
        ALTER TABLE document_chunks ADD COLUMN IF NOT EXISTS section_heading VARCHAR(255);
        ALTER TABLE document_chunks ADD COLUMN IF NOT EXISTS embeddings vector(384);
        ALTER TABLE document_chunks ADD COLUMN IF NOT EXISTS embedding_id VARCHAR(255);
        ALTER TABLE document_chunks ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP;
        ALTER TABLE document_chunks ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ;
    """)
    ensure_serial_no(cur, "document_chunks", "id")
    cur.execute("""
        UPDATE document_chunks
        SET doc_chunk_id = COALESCE(doc_chunk_id, gen_random_uuid()),
            doc_id = COALESCE(doc_id, document_id),
            doc_index = COALESCE(doc_index, chunk_index),
            retrieval_score = COALESCE(retrieval_score, 1.0),
            embeddings = COALESCE(embeddings, embedding),
            embedding_id = COALESCE(embedding_id, COALESCE(chunk_id, document_id || '-P' || COALESCE(page_number, 1)::text || '-C' || COALESCE(chunk_index, 1)::text)),
            section_heading = COALESCE(
                section_heading,
                LEFT(NULLIF(TRIM(split_part(content, E'\n', 1)), ''), 255),
                source_file
            ),
            created_at = COALESCE(created_at, CURRENT_TIMESTAMP);
    """)

    # policy_chunks
    cur.execute("""
        ALTER TABLE policy_chunks ADD COLUMN IF NOT EXISTS policy_chunk_id UUID;
        ALTER TABLE policy_chunks ADD COLUMN IF NOT EXISTS retrieval_score DOUBLE PRECISION DEFAULT 1.0;
        ALTER TABLE policy_chunks ADD COLUMN IF NOT EXISTS embeddings vector(384);
    """)
    ensure_serial_no(cur, "policy_chunks", "created_at NULLS LAST, id")
    cur.execute("""
        UPDATE policy_chunks
        SET policy_chunk_id = COALESCE(policy_chunk_id, id),
            retrieval_score = COALESCE(retrieval_score, 1.0),
            embeddings = COALESCE(embeddings, embedding);
    """)

    # rules
    cur.execute("""
        ALTER TABLE rules ADD COLUMN IF NOT EXISTS rules_id UUID;
        ALTER TABLE rules ADD COLUMN IF NOT EXISTS rule_name VARCHAR(255);
        ALTER TABLE rules ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP;
    """)
    ensure_serial_no(cur, "rules", "created_at NULLS LAST, id")
    cur.execute("""
        UPDATE rules
        SET rules_id = COALESCE(rules_id, id),
            rule_name = COALESCE(rule_name, name),
            updated_at = COALESCE(updated_at, created_at, CURRENT_TIMESTAMP),
            policy_id = COALESCE(policy_id, (SELECT id FROM policies ORDER BY created_at ASC LIMIT 1));
    """)

    # -------------------------------------------------------------------------
    # 5. CHAT_MESSAGES & CHAT_ANALYSIS (with Citation file_type JSON enrichment)
    # -------------------------------------------------------------------------
    print("5/10 Migrating chat_messages and creating chat_analysis...")
    cur.execute("""
        ALTER TABLE chat_messages ADD COLUMN IF NOT EXISTS message_id UUID;
        ALTER TABLE chat_messages ADD COLUMN IF NOT EXISTS user_id UUID REFERENCES users(id) ON DELETE SET NULL;
        ALTER TABLE chat_messages ADD COLUMN IF NOT EXISTS user_message TEXT;
        ALTER TABLE chat_messages ADD COLUMN IF NOT EXISTS assistant_response TEXT;
        ALTER TABLE chat_messages ADD COLUMN IF NOT EXISTS site_id UUID REFERENCES sites(id) ON DELETE SET NULL;
        ALTER TABLE chat_messages ADD COLUMN IF NOT EXISTS memory_used BOOLEAN DEFAULT FALSE;
        ALTER TABLE chat_messages ADD COLUMN IF NOT EXISTS rag_used BOOLEAN DEFAULT FALSE;
        ALTER TABLE chat_messages ADD COLUMN IF NOT EXISTS confidence_score DOUBLE PRECISION DEFAULT 0.90;
        ALTER TABLE chat_messages ADD COLUMN IF NOT EXISTS final_agent_reply TEXT;
        ALTER TABLE chat_messages ADD COLUMN IF NOT EXISTS intent_label VARCHAR(100);
        ALTER TABLE chat_messages ADD COLUMN IF NOT EXISTS risk_level VARCHAR(50);
        ALTER TABLE chat_messages ADD COLUMN IF NOT EXISTS safety_action TEXT;
    """)
    ensure_serial_no(cur, "chat_messages", "created_at NULLS LAST, id")

    # Fill user_id and site_id from chat_sessions
    cur.execute("""
        UPDATE chat_messages cm
        SET message_id = COALESCE(cm.message_id, cm.id),
            user_id = COALESCE(cm.user_id, cs.user_id),
            site_id = COALESCE(cm.site_id, cs.site_id, (SELECT id FROM sites ORDER BY created_at ASC LIMIT 1))
        FROM chat_sessions cs
        WHERE cm.session_id = cs.id;
    """)

    # Pair user & assistant messages per session + enrich citations JSON with file_type
    cur.execute("""
        SELECT id, session_id, role, content, citations, attached_media_id
        FROM chat_messages
        ORDER BY session_id, created_at ASC, id ASC;
    """)
    all_msgs = cur.fetchall()

    by_session = {}
    for row in all_msgs:
        by_session.setdefault(row[1], []).append(row)

    for sid, rows in by_session.items():
        last_user_text = ""
        has_prior_turns = len(rows) > 2
        for idx, (mid, _, role, content, citations, attached_media_id) in enumerate(rows):
            c_low = (content or "").lower()
            next_asst = ""
            if role == "user":
                last_user_text = content or ""
                for j in range(idx + 1, len(rows)):
                    if rows[j][2] == "assistant":
                        next_asst = rows[j][3] or ""
                        break
            u_msg = last_user_text if role == "assistant" else (content or "")
            a_resp = (content or "") if role == "assistant" else next_asst
            combined_low = f"{u_msg} {a_resp}".lower()

            # Enrich citations with file_type
            updated_citations = citations
            rag_flag = False
            if isinstance(citations, list) and len(citations) > 0:
                rag_flag = True
                enriched = []
                for c in citations:
                    if isinstance(c, dict):
                        c_copy = dict(c)
                        c_copy["file_type"] = classify_citation_file_type(c_copy)
                        enriched.append(c_copy)
                updated_citations = enriched
            elif any(k in combined_low for k in ("policy", "clause", "whp-", "shb-", "clearance", "handbook")):
                rag_flag = True

            if attached_media_id or any(k in combined_low for k in ("visual evidence", "ppe violation", "video", ".jpg", ".mp4", "image")):
                intent = "vision_inspection"
            elif any(k in combined_low for k in ("database", "audit_logs", "registered", "how many sites", "audit log")):
                intent = "database_query"
            elif any(k in combined_low for k in ("ticket", "tck-", "remediation", "approve")):
                intent = "ticket_remediation"
            elif rag_flag:
                intent = "policy_query"
            else:
                intent = "general_assistant"

            if "fail" in combined_low or "violation" in combined_low or "critical" in combined_low or "high" in combined_low:
                risk = "high"
                action = "Immediate supervisor verification & PPE/walkway corrective action required."
            elif "warning" in combined_low or "ticket" in combined_low or "spill" in combined_low or "fire exit" in combined_low:
                risk = "medium"
                action = "Log incident and monitor site compliance checklist."
            else:
                risk = "low"
                action = "No immediate hazard detected; continue standard monitoring."

            conf = 0.94 if (rag_flag and role == "assistant") else (0.91 if role == "assistant" else 1.0)

            cur.execute("""
                UPDATE chat_messages
                SET user_message = %s,
                    assistant_response = %s,
                    final_agent_reply = %s,
                    memory_used = %s,
                    rag_used = %s,
                    confidence_score = %s,
                    intent_label = %s,
                    risk_level = %s,
                    safety_action = %s,
                    citations = %s
                WHERE id = %s;
            """, (
                u_msg or None,
                a_resp or None,
                a_resp or None,
                has_prior_turns,
                rag_flag,
                conf,
                intent,
                risk,
                action,
                Json(updated_citations) if updated_citations is not None else None,
                mid,
            ))

    # Create & populate chat_analysis
    cur.execute("CREATE SEQUENCE IF NOT EXISTS chat_analysis_serial_no_seq;")
    cur.execute("""
        CREATE TABLE IF NOT EXISTS chat_analysis (
            serial_no INTEGER DEFAULT nextval('chat_analysis_serial_no_seq'),
            analysis_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            session_id UUID NOT NULL REFERENCES chat_sessions(id) ON DELETE CASCADE,
            user_id UUID REFERENCES users(id) ON DELETE SET NULL,
            summary TEXT,
            risk_level VARCHAR(50),
            safety_action TEXT,
            recommanded_followups JSONB,
            created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
        );
    """)

    cur.execute("""
        SELECT cs.id, cs.user_id, cs.title, cs.created_at, cs.updated_at
        FROM chat_sessions cs
        WHERE EXISTS (SELECT 1 FROM chat_messages cm WHERE cm.session_id = cs.id)
          AND NOT EXISTS (SELECT 1 FROM chat_analysis ca WHERE ca.session_id = cs.id);
    """)
    for cs_id, cs_uid, cs_title, cs_created, cs_updated in cur.fetchall():
        cur.execute("""
            SELECT risk_level, safety_action, intent_label, COALESCE(assistant_response, content)
            FROM chat_messages
            WHERE session_id = %s
            ORDER BY created_at DESC LIMIT 1;
        """, (cs_id,))
        last_info = cur.fetchone()
        risk = last_info[0] if last_info else "low"
        action = last_info[1] if last_info else "Standard operational follow-up."
        intent = last_info[2] if last_info else "general_assistant"
        snippet = ((last_info[3] or "") if last_info else "").replace("\n", " ").strip()[:220]
        summary = f"{cs_title}: {snippet}" if snippet else (cs_title or "Operations Intelligence Session")
        followups = [
            "Review cited safety policy clauses",
            "Verify remediation status on active site dashboard" if risk != "low" else "Continue scheduled site monitoring",
        ]
        cur.execute("""
            INSERT INTO chat_analysis (session_id, user_id, summary, risk_level, safety_action, recommanded_followups, created_at, updated_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s);
        """, (cs_id, cs_uid, summary, risk, action, Json({"intent": intent, "actions": followups}), cs_created, cs_updated or cs_created))

    ensure_serial_no(cur, "chat_analysis", "created_at NULLS LAST, analysis_id")

    # -------------------------------------------------------------------------
    # 6. AGENT_RUNS & AGENT_TOOL_CALLS
    # -------------------------------------------------------------------------
    print("6/10 Migrating agent_runs and agent_tool_calls...")
    cur.execute("""
        ALTER TABLE agent_runs ADD COLUMN IF NOT EXISTS agent_runs_id UUID;
        ALTER TABLE agent_runs ADD COLUMN IF NOT EXISTS input TEXT;
        ALTER TABLE agent_runs ADD COLUMN IF NOT EXISTS output TEXT;
        ALTER TABLE agent_runs ADD COLUMN IF NOT EXISTS started_at TIMESTAMPTZ;
        ALTER TABLE agent_runs ADD COLUMN IF NOT EXISTS completed_at TIMESTAMPTZ;
        ALTER TABLE agent_runs ADD COLUMN IF NOT EXISTS error TEXT;
    """)
    ensure_serial_no(cur, "agent_runs", "created_at NULLS LAST, id")
    cur.execute("""
        UPDATE agent_runs ar
        SET agent_runs_id = COALESCE(ar.agent_runs_id, ar.id),
            input = COALESCE(ar.input, ar.question),
            started_at = COALESCE(ar.started_at, ar.created_at),
            completed_at = COALESCE(
                ar.completed_at,
                ar.created_at + make_interval(secs => GREATEST(COALESCE(ar.latency, 100)::double precision, 1.0) / 1000.0)
            ),
            output = COALESCE(
                ar.output,
                (
                    SELECT cm.content FROM chat_messages cm
                    WHERE cm.session_id = ar.session_id AND cm.role = 'assistant'
                      AND cm.created_at >= ar.created_at - INTERVAL '30 seconds'
                    ORDER BY cm.created_at ASC LIMIT 1
                ),
                'Completed via ' || COALESCE(ar.route, 'agent') || ' route (' || COALESCE(ar.status, 'success') || ').'
            ),
            error = CASE WHEN ar.status = 'error' THEN COALESCE(ar.error, 'Agent execution error recorded.') ELSE NULL END;
    """)

    cur.execute("""
        ALTER TABLE agent_tool_calls ADD COLUMN IF NOT EXISTS agent_tool_calls_id UUID;
        ALTER TABLE agent_tool_calls ADD COLUMN IF NOT EXISTS arguments JSONB;
        ALTER TABLE agent_tool_calls ADD COLUMN IF NOT EXISTS result JSONB;
        ALTER TABLE agent_tool_calls ADD COLUMN IF NOT EXISTS status VARCHAR(50) DEFAULT 'success';
    """)
    # Populate historical tool calls from agent_runs.tools_called if empty
    cur.execute("SELECT COUNT(*) FROM agent_tool_calls;")
    if cur.fetchone()[0] == 0:
        cur.execute("""
            SELECT id, tools_called, status, created_at
            FROM agent_runs
            WHERE tools_called IS NOT NULL AND jsonb_typeof(tools_called) = 'array' AND jsonb_array_length(tools_called) > 0;
        """)
        for run_id, tools_arr, run_status, run_created in cur.fetchall():
            for tc in tools_arr:
                if isinstance(tc, dict):
                    t_name = str(tc.get("name") or tc.get("tool") or "agent_tool")[:100]
                    t_args = tc.get("arguments") or {}
                    t_res = tc.get("result") or {"summary": f"Executed {t_name} during run."}
                    tc_id = uuid.uuid4()
                    is_err = (run_status == "error")
                    cur.execute("""
                        INSERT INTO agent_tool_calls (id, agent_tool_calls_id, agent_run_id, tool_name, tool_args, tool_result, arguments, result, latency_ms, is_error, status, created_at)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 25.0, %s, %s, %s);
                    """, (str(tc_id), str(tc_id), run_id, t_name, Json(t_args), Json(t_res), Json(t_args), Json(t_res), is_err, "failure" if is_err else "success", run_created))

    ensure_serial_no(cur, "agent_tool_calls", "created_at NULLS LAST, id")
    cur.execute("""
        UPDATE agent_tool_calls
        SET agent_tool_calls_id = COALESCE(agent_tool_calls_id, id),
            arguments = COALESCE(arguments, tool_args::jsonb),
            result = COALESCE(result, tool_result::jsonb),
            status = COALESCE(status, CASE WHEN is_error THEN 'failure' ELSE 'success' END);
    """)

    # -------------------------------------------------------------------------
    # 7. JOBS, NOTIFICATIONS, REPORTS, AUDIT_LOGS
    # -------------------------------------------------------------------------
    print("7/10 Migrating jobs, notifications, reports, audit_logs...")
    cur.execute("""
        ALTER TABLE jobs ADD COLUMN IF NOT EXISTS job_id UUID;
        ALTER TABLE jobs ADD COLUMN IF NOT EXISTS result JSONB;
        ALTER TABLE jobs ADD COLUMN IF NOT EXISTS error TEXT;
    """)
    ensure_serial_no(cur, "jobs", "created_at NULLS LAST, id")
    cur.execute("""
        UPDATE jobs
        SET job_id = COALESCE(job_id, id),
            result = COALESCE(result, result_payload::jsonb),
            error = COALESCE(error, error_message);
    """)

    cur.execute("""
        ALTER TABLE notifications ADD COLUMN IF NOT EXISTS notifications_id UUID;
        ALTER TABLE notifications ADD COLUMN IF NOT EXISTS recipient_user_id UUID REFERENCES users(id) ON DELETE CASCADE;
        ALTER TABLE notifications ADD COLUMN IF NOT EXISTS status VARCHAR(50) DEFAULT 'unread';
    """)
    # Seed helpful notifications from recent proposed/pending tickets if notifications table is empty
    cur.execute("SELECT COUNT(*) FROM notifications;")
    if cur.fetchone()[0] == 0:
        cur.execute("""
            SELECT COALESCE(assigned_to, created_by, (SELECT id FROM users WHERE role = 'admin' LIMIT 1)),
                   COALESCE(title, 'Compliance Remediation Ticket'),
                   COALESCE(description, 'Ticket awaiting review.'),
                   status,
                   id
            FROM tickets
            ORDER BY created_at DESC LIMIT 5;
        """)
        for uid, t_title, t_desc, t_status, tid in cur.fetchall():
            if uid:
                nid = uuid.uuid4()
                n_status = "read" if t_status in ("approved", "resolved") else "unread"
                cur.execute("""
                    INSERT INTO notifications (id, notifications_id, user_id, recipient_user_id, title, message, notification_type, is_read, status, link_url, created_at)
                    VALUES (%s, %s, %s, %s, %s, %s, 'ticket_alert', %s, %s, %s, CURRENT_TIMESTAMP);
                """, (str(nid), str(nid), uid, uid, f"Ticket Review: {t_title}"[:255], t_desc, n_status == "read", n_status, f"/tickets/{tid}"))

    ensure_serial_no(cur, "notifications", "created_at NULLS LAST, id")
    cur.execute("""
        UPDATE notifications
        SET notifications_id = COALESCE(notifications_id, id),
            recipient_user_id = COALESCE(recipient_user_id, user_id),
            status = COALESCE(status, CASE WHEN is_read THEN 'read' ELSE 'unread' END);
    """)

    cur.execute("""
        ALTER TABLE reports ADD COLUMN IF NOT EXISTS reports_id UUID;
        ALTER TABLE reports ADD COLUMN IF NOT EXISTS report_type VARCHAR(50) DEFAULT 'pdf';
        ALTER TABLE reports ADD COLUMN IF NOT EXISTS status VARCHAR(50) DEFAULT 'completed';
    """)
    ensure_serial_no(cur, "reports", "created_at NULLS LAST, id")
    cur.execute("""
        UPDATE reports
        SET reports_id = COALESCE(reports_id, id),
            report_type = COALESCE(report_type, format, 'pdf'),
            status = COALESCE(status, 'completed');
    """)

    cur.execute("""
        ALTER TABLE audit_logs ADD COLUMN IF NOT EXISTS audit_logs_id UUID;
    """)
    ensure_serial_no(cur, "audit_logs", "created_at NULLS LAST, id")
    cur.execute("""
        UPDATE audit_logs SET audit_logs_id = COALESCE(audit_logs_id, id);
    """)

    # -------------------------------------------------------------------------
    # 8. KEEP AS-IS TABLES + ADD SERIAL_NO
    # -------------------------------------------------------------------------
    print("8/10 Adding serial_no to OCR, extractions, and alembic_version tables...")
    ensure_serial_no(cur, "ocr_reports", "timestamp NULLS LAST, report_id")
    ensure_serial_no(cur, "ocr_entities", "entity_id")
    ensure_serial_no(cur, "ocr_compliance_checks", "check_id")
    ensure_serial_no(cur, "ocr_genai_contexts", "context_id")
    ensure_serial_no(cur, "ocr_review_queue", "entity_id")
    ensure_serial_no(cur, "extractions", "created_at NULLS LAST, id")
    ensure_serial_no(cur, "alembic_version", "version_num")

    # -------------------------------------------------------------------------
    # 9. CV TABLES (KEEP ALL EXISTING CV DATA CONSTANT + ALIGN COLUMNS)
    # -------------------------------------------------------------------------
    print("9/10 Aligning CV tables (detections, tracking_results, zone_configs) keeping CV data constant...")
    cur.execute("""
        ALTER TABLE detections ADD COLUMN IF NOT EXISTS detections_id UUID;
        ALTER TABLE detections ADD COLUMN IF NOT EXISTS bounding_box JSONB;
        ALTER TABLE detections ADD COLUMN IF NOT EXISTS frame_number INTEGER;
        ALTER TABLE detections ADD COLUMN IF NOT EXISTS timestamp_seconds DOUBLE PRECISION;
    """)
    ensure_serial_no(cur, "detections", "created_at NULLS LAST, id")
    cur.execute("""
        UPDATE detections
        SET detections_id = COALESCE(detections_id, id),
            bounding_box = COALESCE(bounding_box, bbox),
            frame_number = COALESCE(frame_number, frame_no, 0),
            timestamp_seconds = COALESCE(timestamp_seconds, ROUND((COALESCE(frame_no, 0)::numeric / 30.0), 2)::double precision);
    """)

    cur.execute("""
        ALTER TABLE tracking_results ADD COLUMN IF NOT EXISTS tracking_results_id UUID;
    """)
    ensure_serial_no(cur, "tracking_results", "created_at NULLS LAST, id")
    cur.execute("""
        UPDATE tracking_results
        SET tracking_results_id = COALESCE(tracking_results_id, id);
    """)

    cur.execute("""
        ALTER TABLE zone_configs ADD COLUMN IF NOT EXISTS zone_configs_id UUID;
        ALTER TABLE zone_configs ADD COLUMN IF NOT EXISTS geometry JSONB;
    """)
    ensure_serial_no(cur, "zone_configs", "created_at NULLS LAST, id")
    cur.execute("""
        UPDATE zone_configs
        SET zone_configs_id = COALESCE(zone_configs_id, id),
            geometry = COALESCE(geometry, coordinates::jsonb);
    """)

    # -------------------------------------------------------------------------
    # 10. INSTALL BEFORE-INSERT SYNC TRIGGERS SO NEW INSERTS POPULATE MIRROR COLS
    # -------------------------------------------------------------------------
    print("10/10 Installing BEFORE INSERT mirror-column triggers...")
    cur.execute("""
        CREATE OR REPLACE FUNCTION sync_sitesense_mirror_cols()
        RETURNS TRIGGER AS $$
        BEGIN
            IF TG_TABLE_NAME = 'users' THEN
                NEW.user_id := COALESCE(NEW.user_id, NEW.id);
                NEW.hashed_password := COALESCE(NEW.hashed_password, NEW.password_hash);
            ELSIF TG_TABLE_NAME = 'sites' THEN
                NEW.site_id := COALESCE(NEW.site_id, NEW.id);
                NEW.is_active := COALESCE(NEW.is_active, NEW.active, TRUE);
            ELSIF TG_TABLE_NAME = 'inspections' THEN
                NEW.inspection_id := COALESCE(NEW.inspection_id, NEW.id);
                NEW.updated_at := COALESCE(NEW.updated_at, NEW.created_at, CURRENT_TIMESTAMP);
            ELSIF TG_TABLE_NAME = 'media' THEN
                NEW.media_id := COALESCE(NEW.media_id, NEW.id);
                NEW.file_name := COALESCE(NEW.file_name, NEW.filename);
                NEW.file_path := COALESCE(NEW.file_path, NEW.path);
                NEW.storage_key := COALESCE(NEW.storage_key, NEW.path);
                NEW.media_type := COALESCE(NEW.media_type, NEW.type);
                NEW.file_size := COALESCE(NEW.file_size, NEW.file_size_bytes);
            ELSIF TG_TABLE_NAME = 'findings' THEN
                NEW.findings_id := COALESCE(NEW.findings_id, NEW.id);
                NEW.description := COALESCE(NEW.description, NEW.reasoning);
                NEW.evidence_reference := COALESCE(NEW.evidence_reference, NEW.evidence_ids);
                NEW.updated_at := COALESCE(NEW.updated_at, NEW.created_at, CURRENT_TIMESTAMP);
            ELSIF TG_TABLE_NAME = 'tickets' THEN
                NEW.ticket_id := COALESCE(NEW.ticket_id, NEW.id);
                NEW.findings_id := COALESCE(NEW.findings_id, NEW.finding_id);
                NEW.due_date := COALESCE(NEW.due_date, COALESCE(NEW.created_at, CURRENT_TIMESTAMP) + INTERVAL '7 days');
                NEW.updated_at := COALESCE(NEW.updated_at, NEW.approved_at, NEW.created_at, CURRENT_TIMESTAMP);
            ELSIF TG_TABLE_NAME = 'policies' THEN
                NEW.policy_id := COALESCE(NEW.policy_id, NEW.id);
                NEW.updated_at := COALESCE(NEW.updated_at, NEW.created_at, CURRENT_TIMESTAMP);
            ELSIF TG_TABLE_NAME = 'policy_chunks' THEN
                NEW.policy_chunk_id := COALESCE(NEW.policy_chunk_id, NEW.id);
                NEW.embeddings := COALESCE(NEW.embeddings, NEW.embedding);
            ELSIF TG_TABLE_NAME = 'document_chunks' THEN
                NEW.doc_chunk_id := COALESCE(NEW.doc_chunk_id, gen_random_uuid());
                NEW.doc_id := COALESCE(NEW.doc_id, NEW.document_id);
                NEW.doc_index := COALESCE(NEW.doc_index, NEW.chunk_index);
                NEW.embeddings := COALESCE(NEW.embeddings, NEW.embedding);
            ELSIF TG_TABLE_NAME = 'rules' THEN
                NEW.rules_id := COALESCE(NEW.rules_id, NEW.id);
                NEW.rule_name := COALESCE(NEW.rule_name, NEW.name);
                NEW.updated_at := COALESCE(NEW.updated_at, NEW.created_at, CURRENT_TIMESTAMP);
            ELSIF TG_TABLE_NAME = 'chat_messages' THEN
                NEW.message_id := COALESCE(NEW.message_id, NEW.id);
            ELSIF TG_TABLE_NAME = 'agent_runs' THEN
                NEW.agent_runs_id := COALESCE(NEW.agent_runs_id, NEW.id);
                NEW.input := COALESCE(NEW.input, NEW.question);
                NEW.started_at := COALESCE(NEW.started_at, NEW.created_at);
            ELSIF TG_TABLE_NAME = 'agent_tool_calls' THEN
                NEW.agent_tool_calls_id := COALESCE(NEW.agent_tool_calls_id, NEW.id);
                NEW.arguments := COALESCE(NEW.arguments, NEW.tool_args::jsonb);
                NEW.result := COALESCE(NEW.result, NEW.tool_result::jsonb);
                NEW.status := COALESCE(NEW.status, CASE WHEN NEW.is_error THEN 'failure' ELSE 'success' END);
            ELSIF TG_TABLE_NAME = 'jobs' THEN
                NEW.job_id := COALESCE(NEW.job_id, NEW.id);
                NEW.result := COALESCE(NEW.result, NEW.result_payload::jsonb);
                NEW.error := COALESCE(NEW.error, NEW.error_message);
            ELSIF TG_TABLE_NAME = 'notifications' THEN
                NEW.notifications_id := COALESCE(NEW.notifications_id, NEW.id);
                NEW.recipient_user_id := COALESCE(NEW.recipient_user_id, NEW.user_id);
                NEW.status := COALESCE(NEW.status, CASE WHEN NEW.is_read THEN 'read' ELSE 'unread' END);
            ELSIF TG_TABLE_NAME = 'reports' THEN
                NEW.reports_id := COALESCE(NEW.reports_id, NEW.id);
                NEW.report_type := COALESCE(NEW.report_type, NEW.format, 'pdf');
            ELSIF TG_TABLE_NAME = 'audit_logs' THEN
                NEW.audit_logs_id := COALESCE(NEW.audit_logs_id, NEW.id);
            ELSIF TG_TABLE_NAME = 'detections' THEN
                NEW.detections_id := COALESCE(NEW.detections_id, NEW.id);
                NEW.bounding_box := COALESCE(NEW.bounding_box, NEW.bbox);
                NEW.frame_number := COALESCE(NEW.frame_number, NEW.frame_no, 0);
                NEW.timestamp_seconds := COALESCE(NEW.timestamp_seconds, ROUND((COALESCE(NEW.frame_no, 0)::numeric / 30.0), 2)::double precision);
            ELSIF TG_TABLE_NAME = 'tracking_results' THEN
                NEW.tracking_results_id := COALESCE(NEW.tracking_results_id, NEW.id);
            ELSIF TG_TABLE_NAME = 'zone_configs' THEN
                NEW.zone_configs_id := COALESCE(NEW.zone_configs_id, NEW.id);
                NEW.geometry := COALESCE(NEW.geometry, NEW.coordinates::jsonb);
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
    """)

    trigger_tables = [
        "users", "sites", "inspections", "media", "findings", "tickets",
        "policies", "policy_chunks", "document_chunks", "rules",
        "chat_messages", "agent_runs", "agent_tool_calls", "jobs",
        "notifications", "reports", "audit_logs", "detections",
        "tracking_results", "zone_configs",
    ]
    for tbl in trigger_tables:
        trg = f"trg_{tbl}_sync_mirror_cols"
        cur.execute(f"DROP TRIGGER IF EXISTS {trg} ON {tbl};")
        cur.execute(f"""
            CREATE TRIGGER {trg}
            BEFORE INSERT ON {tbl}
            FOR EACH ROW
            EXECUTE FUNCTION sync_sitesense_mirror_cols();
        """)

    # Verification summary
    print("\n--- FINAL NEON SCHEMA & ROW SUMMARY ---")
    verify_tables = [
        "users", "sites", "inspections", "media", "findings", "tickets", "ticket",
        "document", "policies", "document_chunks", "policy_chunks", "rules",
        "chat_messages", "chat_analysis", "agent_runs", "agent_tool_calls",
        "jobs", "notifications", "reports", "audit_logs",
        "ocr_reports", "ocr_entities", "ocr_compliance_checks",
        "ocr_genai_contexts", "ocr_review_queue", "extractions", "alembic_version",
        "detections", "tracking_results", "zone_configs",
    ]
    for tbl in verify_tables:
        cur.execute(f'SELECT COUNT(*) FROM "{tbl}";')
        cnt = cur.fetchone()[0]
        cur.execute("""
            SELECT COUNT(*) FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = %s;
        """, (tbl,))
        col_cnt = cur.fetchone()[0]
        print(f"  {tbl:<24} | cols={col_cnt:<3} | rows={cnt}")

    conn.close()
    print("\nSchema v3 migration completed successfully!")


if __name__ == "__main__":
    run_migration()
