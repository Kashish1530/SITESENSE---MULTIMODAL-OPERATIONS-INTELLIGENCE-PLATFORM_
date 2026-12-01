"""
SITESENSE - Neon Schema v4 (Column Ordering + Base 'ticket' Table)
Reorders columns on all Neon PostgreSQL tables inside a single atomic transaction
so that serial_no and all specified columns appear first in exact order in Neon Console,
converts 'ticket' from a view into a real base table (with an INSTEAD OF writable view 'tickets'
for backend ORM/API compatibility), and preserves 100% of existing data, FKs, indexes,
sequences, and Computer Vision rows.
"""

import sys
from pathlib import Path
import psycopg2

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from agentic.tools.query_database import get_db_url


DESIRED_FRONT_COLS = {
    "users": [
        "serial_no", "user_id", "first_name", "last_name", "supervision", "site_id",
        "gender", "phone_number", "is_valid", "address", "city", "state", "country",
        "pincode", "email", "hashed_password", "role", "is_active",
        "created_at", "updated_at", "last_login_at",
    ],
    "sites": [
        "serial_no", "site_id", "user_id", "name", "type", "city", "state",
        "country", "pincode", "is_active", "created_at", "updated_at",
    ],
    "inspections": [
        "serial_no", "inspection_id", "site_id", "user_id", "status", "job_id",
        "pass_rate", "summary", "comments", "created_at", "updated_at",
    ],
    "media": [
        "serial_no", "media_id", "inspection_id", "file_name", "file_path",
        "storage_key", "media_type", "mime_type", "file_size", "uploaded_by", "created_at",
    ],
    "findings": [
        "serial_no", "findings_id", "inspection_id", "rule_id", "title",
        "description", "severity", "status", "media_id", "evidence_reference",
        "created_at", "updated_at",
    ],
    "tickets": [
        "serial_no", "ticket_id", "findings_id", "inspection_id", "title",
        "description", "status", "created_by", "assigned_to", "due_date",
        "approved_by", "approved_at", "resolution_notes", "created_at", "updated_at",
    ],
    "policies": [
        "serial_no", "policy_id", "site_id", "title", "version", "source_file",
        "file_path", "description", "effective_date", "status", "created_at", "updated_at",
    ],
    "document_chunks": [
        "serial_no", "doc_chunk_id", "doc_id", "doc_index", "retrieval_score",
        "content", "page_number", "section_heading", "embeddings", "embedding_id",
        "created_at", "deleted_at",
    ],
    "policy_chunks": [
        "serial_no", "policy_chunk_id", "policy_id", "chunk_index", "retrieval_score",
        "content", "page_number", "section_heading", "embeddings", "embedding_id", "created_at",
    ],
    "rules": [
        "serial_no", "rules_id", "policy_id", "rule_name", "description",
        "rule_type", "parameters", "policy_ref", "severity", "is_active",
        "created_at", "updated_at",
    ],
    "chat_messages": [
        "serial_no", "message_id", "session_id", "user_id", "user_message",
        "assistant_response", "site_id", "memory_used", "rag_used",
        "confidence_score", "final_agent_reply", "intent_label", "risk_level",
        "safety_action", "attached_media_id", "created_at", "citations",
    ],
    "agent_runs": [
        "serial_no", "agent_runs_id", "user_id", "session_id", "status",
        "input", "output", "started_at", "completed_at", "error",
    ],
    "agent_tool_calls": [
        "serial_no", "agent_tool_calls_id", "agent_run_id", "tool_name",
        "arguments", "result", "status", "created_at",
    ],
    "jobs": [
        "serial_no", "job_id", "inspection_id", "job_type", "status",
        "progress", "result", "error", "created_at", "started_at", "completed_at",
    ],
    "notifications": [
        "serial_no", "notifications_id", "recipient_user_id", "title",
        "message", "notification_type", "status", "created_at",
    ],
    "reports": [
        "serial_no", "reports_id", "inspection_id", "generated_by",
        "report_type", "file_path", "status", "created_at",
    ],
    "audit_logs": [
        "serial_no", "audit_logs_id", "user_id", "action", "entity_type",
        "entity_id", "details", "ip_address", "user_agent", "created_at",
    ],
    "ocr_reports": ["serial_no"],
    "ocr_entities": ["serial_no"],
    "ocr_compliance_checks": ["serial_no"],
    "ocr_genai_contexts": ["serial_no"],
    "ocr_review_queue": ["serial_no"],
    "extractions": ["serial_no"],
    "alembic_version": ["serial_no"],
    "detections": [
        "serial_no", "detections_id", "media_id", "class_name", "confidence",
        "bounding_box", "frame_number", "timestamp_seconds", "created_at",
    ],
    "tracking_results": [
        "serial_no", "tracking_results_id", "media_id", "track_id",
        "start_frame", "end_frame", "dwell_time_seconds", "trajectory",
        "counting_line_crossed", "created_at",
    ],
    "zone_configs": [
        "serial_no", "zone_configs_id", "site_id", "name", "zone_type",
        "geometry", "is_active", "created_at", "updated_at",
    ],
}


def run_reorder() -> None:
    db_url = get_db_url()
    print("Connecting to Neon PostgreSQL...")
    conn = psycopg2.connect(db_url)
    conn.autocommit = False
    cur = conn.cursor()

    try:
        # 1. Record pre-migration row counts for every target table
        target_tables = list(DESIRED_FRONT_COLS.keys())
        pre_counts = {}
        for t in target_tables:
            cur.execute(f'SELECT COUNT(*) FROM "{t}";')
            pre_counts[t] = cur.fetchone()[0]

        # 2. Drop the legacy 'ticket' view if present so we can replace it cleanly later
        cur.execute("DROP VIEW IF EXISTS ticket CASCADE;")

        # 3. Capture all outgoing + incoming constraints and non-constraint indexes across public
        cur.execute("""
            SELECT c.relname AS table_name, con.conname, con.contype,
                   pg_catalog.pg_get_constraintdef(con.oid, true) AS condef
            FROM pg_constraint con
            JOIN pg_class c ON c.oid = con.conrelid
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = 'public' AND c.relkind = 'r'
            ORDER BY c.relname, CASE con.contype WHEN 'p' THEN 1 WHEN 'u' THEN 2 WHEN 'c' THEN 3 ELSE 4 END;
        """)
        all_constraints = cur.fetchall()

        cur.execute("""
            SELECT i.tablename, i.indexname, i.indexdef
            FROM pg_indexes i
            WHERE i.schemaname = 'public'
              AND NOT EXISTS (
                  SELECT 1 FROM pg_constraint con
                  JOIN pg_class c ON c.oid = con.conrelid
                  JOIN pg_namespace n ON n.oid = c.relnamespace
                  WHERE n.nspname = 'public' AND c.relname = i.tablename AND con.conname = i.indexname
              )
            ORDER BY i.tablename, i.indexname;
        """)
        all_indexes = cur.fetchall()

        # 4. Drop all foreign keys in public schema temporarily so tables can be rebuilt cleanly
        for t_name, con_name, con_type, _ in all_constraints:
            if con_type == "f":
                cur.execute(f'ALTER TABLE "{t_name}" DROP CONSTRAINT IF EXISTS "{con_name}";')

        # 5. Rebuild each target table with exact front_cols + trailing compatibility cols
        for t in target_tables:
            cur.execute("""
                SELECT a.attname,
                       pg_catalog.format_type(a.atttypid, a.atttypmod) AS col_type,
                       a.attnotnull,
                       pg_catalog.pg_get_expr(ad.adbin, ad.adrelid) AS col_default
                FROM pg_attribute a
                JOIN pg_class c ON a.attrelid = c.oid
                JOIN pg_namespace n ON n.oid = c.relnamespace
                LEFT JOIN pg_attrdef ad ON ad.adrelid = a.attrelid AND ad.adnum = a.attnum
                WHERE n.nspname = 'public'
                  AND c.relname = %s
                  AND a.attnum > 0
                  AND NOT a.attisdropped
                ORDER BY a.attnum;
            """, (t,))
            col_meta = {r[0]: (r[1], r[2], r[3]) for r in cur.fetchall()}

            front = [c for c in DESIRED_FRONT_COLS[t] if c in col_meta]
            rest = [c for c in col_meta if c not in front]
            ordered_cols = front + rest

            col_defs = []
            for col in ordered_cols:
                ctype, not_null, cdefault = col_meta[col]
                d = f'"{col}" {ctype}'
                if cdefault is not None:
                    d += f" DEFAULT {cdefault}"
                if not_null:
                    d += " NOT NULL"
                col_defs.append(d)

            # Detach any sequences currently owned by columns of t so DROP TABLE won't drop them
            cur.execute("""
                SELECT seq.relname, attr.attname
                FROM pg_depend d
                JOIN pg_class seq ON seq.oid = d.objid AND seq.relkind = 'S'
                JOIN pg_class tbl ON tbl.oid = d.refobjid
                JOIN pg_namespace n ON n.oid = tbl.relnamespace
                JOIN pg_attribute attr ON attr.attrelid = tbl.oid AND attr.attnum = d.refobjsubid
                WHERE n.nspname = 'public' AND tbl.relname = %s AND d.deptype = 'a';
            """, (t,))
            owned_seqs = cur.fetchall()
            for seq_n, _ in owned_seqs:
                cur.execute(f'ALTER SEQUENCE "{seq_n}" OWNED BY NONE;')

            tmp = f"{t}__v4_tmp"
            cur.execute(f'DROP TABLE IF EXISTS "{tmp}";')
            cur.execute(f'CREATE TABLE "{tmp}" ({", ".join(col_defs)});')

            col_list = ", ".join(f'"{c}"' for c in ordered_cols)
            cur.execute(f'INSERT INTO "{tmp}" ({col_list}) SELECT {col_list} FROM "{t}";')
            cur.execute(f'DROP TABLE "{t}";')
            cur.execute(f'ALTER TABLE "{tmp}" RENAME TO "{t}";')

            for seq_n, col_n in owned_seqs:
                cur.execute(f'ALTER SEQUENCE "{seq_n}" OWNED BY "{t}"."{col_n}";')

            # Restore sequence ownership if table uses serial_no_seq
            seq_name = f"{t}_serial_no_seq"
            cur.execute("SELECT 1 FROM pg_class WHERE relkind='S' AND relname=%s;", (seq_name,))
            if cur.fetchone():
                cur.execute(f'ALTER SEQUENCE "{seq_name}" OWNED BY "{t}".serial_no;')

            # Restore PK, UNIQUE, CHECK constraints on this table
            for tbl_c, con_name, con_type, con_def in all_constraints:
                if tbl_c == t and con_type in ("p", "u", "c"):
                    cur.execute(f'ALTER TABLE "{t}" ADD CONSTRAINT "{con_name}" {con_def};')

            # Restore non-constraint indexes on this table
            for tbl_i, idx_name, idx_def in all_indexes:
                if tbl_i == t:
                    cur.execute(idx_def + ";")

        # 6. Restore all foreign key constraints
        for t_name, con_name, con_type, con_def in all_constraints:
            if con_type == "f":
                cur.execute(f'ALTER TABLE "{t_name}" ADD CONSTRAINT "{con_name}" {con_def};')

        # 7. Rename base table 'tickets' -> 'ticket' (keeping FKs/indexes cleanly!)
        #    and create writable INSTEAD OF view 'tickets' for backend ORM/raw SQL compatibility
        cur.execute("""
            SELECT c.relname, con.conname, pg_catalog.pg_get_constraintdef(con.oid, true)
            FROM pg_constraint con
            JOIN pg_class c ON c.oid = con.conrelid
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = 'public' AND c.relname = 'tickets' AND con.contype = 'f';
        """)
        ticket_fks = cur.fetchall()
        for _, con_name, _ in ticket_fks:
            cur.execute(f'ALTER TABLE tickets DROP CONSTRAINT "{con_name}";')

        cur.execute("DROP TRIGGER IF EXISTS trg_tickets_sync_mirror_cols ON tickets;")
        cur.execute("DROP TABLE IF EXISTS ticket;")
        cur.execute("ALTER TABLE tickets RENAME TO ticket;")
        cur.execute("ALTER SEQUENCE IF EXISTS tickets_serial_no_seq OWNED BY ticket.serial_no;")

        for _, con_name, con_def in ticket_fks:
            new_con_name = con_name.replace("tickets_", "ticket_")
            cur.execute(f'ALTER TABLE ticket ADD CONSTRAINT "{new_con_name}" {con_def};')

        # Re-install BEFORE INSERT triggers on all tables (using 'ticket' instead of 'tickets')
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
                ELSIF TG_TABLE_NAME = 'ticket' OR TG_TABLE_NAME = 'tickets' THEN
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
            "users", "sites", "inspections", "media", "findings", "ticket",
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

        # 8. Expose updatable view 'tickets' backed by base table 'ticket'
        cur.execute("""
            CREATE OR REPLACE VIEW tickets AS
            SELECT id, finding_id, inspection_id, title, description, priority,
                   status, proposed_by_agent, created_by, approved_by,
                   created_at, approved_at, serial_no, ticket_id, findings_id,
                   assigned_to, due_date, resolution_notes, updated_at
            FROM ticket;

            CREATE OR REPLACE FUNCTION tickets_view_dml()
            RETURNS TRIGGER AS $$
            DECLARE
                v_id UUID;
            BEGIN
                IF TG_OP = 'INSERT' THEN
                    v_id := COALESCE(NEW.id, NEW.ticket_id, gen_random_uuid());
                    INSERT INTO ticket (
                        id, ticket_id, finding_id, findings_id, inspection_id,
                        title, description, priority, status, proposed_by_agent,
                        created_by, assigned_to, due_date, approved_by, approved_at,
                        resolution_notes, created_at, updated_at
                    ) VALUES (
                        v_id, COALESCE(NEW.ticket_id, v_id),
                        COALESCE(NEW.finding_id, NEW.findings_id),
                        COALESCE(NEW.findings_id, NEW.finding_id),
                        NEW.inspection_id, COALESCE(NEW.title, ''), COALESCE(NEW.description, ''),
                        COALESCE(NEW.priority, 'medium'), COALESCE(NEW.status, 'proposed'),
                        COALESCE(NEW.proposed_by_agent, FALSE), NEW.created_by, NEW.assigned_to,
                        COALESCE(NEW.due_date, CURRENT_TIMESTAMP + INTERVAL '7 days'),
                        NEW.approved_by, NEW.approved_at, NEW.resolution_notes,
                        COALESCE(NEW.created_at, CURRENT_TIMESTAMP),
                        COALESCE(NEW.updated_at, CURRENT_TIMESTAMP)
                    )
                    RETURNING id, finding_id, inspection_id, title, description, priority,
                              status, proposed_by_agent, created_by, approved_by,
                              created_at, approved_at, serial_no, ticket_id, findings_id,
                              assigned_to, due_date, resolution_notes, updated_at
                    INTO NEW.id, NEW.finding_id, NEW.inspection_id, NEW.title, NEW.description,
                         NEW.priority, NEW.status, NEW.proposed_by_agent, NEW.created_by,
                         NEW.approved_by, NEW.created_at, NEW.approved_at, NEW.serial_no,
                         NEW.ticket_id, NEW.findings_id, NEW.assigned_to, NEW.due_date,
                         NEW.resolution_notes, NEW.updated_at;
                    RETURN NEW;
                ELSIF TG_OP = 'UPDATE' THEN
                    UPDATE ticket
                    SET finding_id = COALESCE(NEW.finding_id, NEW.findings_id),
                        findings_id = COALESCE(NEW.findings_id, NEW.finding_id),
                        inspection_id = NEW.inspection_id,
                        title = NEW.title,
                        description = NEW.description,
                        priority = NEW.priority,
                        status = NEW.status,
                        proposed_by_agent = NEW.proposed_by_agent,
                        created_by = NEW.created_by,
                        assigned_to = NEW.assigned_to,
                        due_date = NEW.due_date,
                        approved_by = NEW.approved_by,
                        approved_at = NEW.approved_at,
                        resolution_notes = NEW.resolution_notes,
                        updated_at = COALESCE(NEW.updated_at, CURRENT_TIMESTAMP)
                    WHERE id = OLD.id;
                    RETURN NEW;
                ELSIF TG_OP = 'DELETE' THEN
                    DELETE FROM ticket WHERE id = OLD.id;
                    RETURN OLD;
                END IF;
                RETURN NULL;
            END;
            $$ LANGUAGE plpgsql;

            DROP TRIGGER IF EXISTS trg_tickets_view_dml ON tickets;
            CREATE TRIGGER trg_tickets_view_dml
            INSTEAD OF INSERT OR UPDATE OR DELETE ON tickets
            FOR EACH ROW EXECUTE FUNCTION tickets_view_dml();
        """)

        # 9. Verify row counts remained identical (and CV data untouched)
        print("\n--- ROW COUNT & COLUMN ORDER VERIFICATION ---")
        for t in target_tables:
            actual_tbl = "ticket" if t == "tickets" else t
            cur.execute(f'SELECT COUNT(*) FROM "{actual_tbl}";')
            cnt = cur.fetchone()[0]
            assert cnt == pre_counts[t], f"Row count mismatch on {actual_tbl}: {cnt} != {pre_counts[t]}"
            cur.execute("""
                SELECT column_name FROM information_schema.columns
                WHERE table_schema='public' AND table_name=%s
                ORDER BY ordinal_position LIMIT 6;
            """, (actual_tbl,))
            first_cols = [r[0] for r in cur.fetchall()]
            print(f"  {actual_tbl:<24} | rows={cnt:<5} | first_cols={first_cols}")

        conn.commit()
        print("\nAtomic v4 Neon schema reorder + 'ticket' base table migration committed!")
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        conn.close()


if __name__ == "__main__":
    run_reorder()
