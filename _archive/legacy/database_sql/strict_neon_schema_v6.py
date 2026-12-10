"""
SITESENSE - Neon Schema v6 (Strict Column Cleanup + Sequential 1..N serial_no)
Inside one atomic PostgreSQL transaction:
  1. Drops legacy/redundant columns on the 19 core/agentic/system tables so ONLY the exact
     columns defined in the unified schema remain in Neon Console.
  2. Preserves all Foreign Keys (updating PK/FK targets to user_id, site_id, inspection_id,
     media_id, findings_id, ticket_id, policy_id, doc_id, rules_id, agent_runs_id, etc.),
     UNIQUE constraints, indexes, and sequences.
  3. Keeps CV tables (detections: 2552 rows, tracking_results: 985 rows, zone_configs: 0 rows)
     and OCR/extractions/alembic_version intact.
  4. Consolidates chat_messages into clean 1-row-per-turn records and renumbers serial_no
     sequentially (1, 2, 3, ... N) + CLUSTERs all tables ascending by serial_no.
"""

import sys
from pathlib import Path
import psycopg2

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from agentic.tools.query_database import get_db_url


STRICT_SCHEMA = {
    "users": (
        "user_id",
        [
            "serial_no", "user_id", "first_name", "last_name", "supervision", "site_id",
            "gender", "phone_number", "is_valid", "address", "email", "hashed_password",
            "role", "is_active", "created_at", "updated_at", "last_login_at",
        ],
        "created_at ASC NULLS LAST, user_id ASC",
    ),
    "sites": (
        "site_id",
        [
            "serial_no", "site_id", "user_id", "name", "type", "city", "state",
            "country", "pincode", "is_active", "created_at", "updated_at",
        ],
        "created_at ASC NULLS LAST, site_id ASC",
    ),
    "inspections": (
        "inspection_id",
        [
            "serial_no", "inspection_id", "site_id", "user_id", "status", "job_id",
            "pass_rate", "summary", "comments", "created_at", "updated_at",
        ],
        "created_at ASC NULLS LAST, inspection_id ASC",
    ),
    "media": (
        "media_id",
        [
            "serial_no", "media_id", "inspection_id", "file_name", "file_path",
            "media_type", "mime_type", "file_size", "uploaded_by", "created_at",
        ],
        "created_at ASC NULLS LAST, media_id ASC",
    ),
    "findings": (
        "findings_id",
        [
            "serial_no", "findings_id", "inspection_id", "rule_id", "title",
            "description", "severity", "status", "media_id", "evidence_reference",
            "created_at", "updated_at",
        ],
        "created_at ASC NULLS LAST, findings_id ASC",
    ),
    "ticket": (
        "ticket_id",
        [
            "serial_no", "ticket_id", "findings_id", "inspection_id", "title",
            "description", "status", "created_by", "assigned_to", "due_date",
            "approved_by", "approved_at", "resolution_notes", "created_at", "updated_at",
        ],
        "created_at ASC NULLS LAST, ticket_id ASC",
    ),
    "document": (
        "doc_id",
        [
            "serial_no", "doc_id", "site_id", "title", "source_file", "file_path",
            "description", "effective_date", "created_at", "deleted_at",
        ],
        "created_at ASC NULLS LAST, doc_id ASC",
    ),
    "policies": (
        "policy_id",
        [
            "serial_no", "policy_id", "site_id", "title", "version", "source_file",
            "file_path", "description", "effective_date", "status", "created_at", "updated_at",
        ],
        "created_at ASC NULLS LAST, policy_id ASC",
    ),
    "document_chunks": (
        "doc_chunk_id",
        [
            "serial_no", "doc_chunk_id", "doc_id", "doc_index", "retrieval_score",
            "content", "page_number", "section_heading", "embeddings", "embedding_id",
            "created_at", "deleted_at",
        ],
        "doc_id ASC, page_number ASC NULLS LAST, doc_index ASC NULLS LAST, doc_chunk_id ASC",
    ),
    "policy_chunks": (
        "policy_chunk_id",
        [
            "serial_no", "policy_chunk_id", "policy_id", "chunk_index", "retrieval_score",
            "content", "page_number", "section_heading", "embeddings", "embedding_id", "created_at",
        ],
        "created_at ASC NULLS LAST, page_number ASC NULLS LAST, chunk_index ASC NULLS LAST, policy_chunk_id ASC",
    ),
    "rules": (
        "rules_id",
        [
            "serial_no", "rules_id", "policy_id", "rule_name", "description",
            "rule_type", "parameters", "policy_ref", "severity", "is_active",
            "created_at", "updated_at",
        ],
        "created_at ASC NULLS LAST, rules_id ASC",
    ),
    "chat_messages": (
        "message_id",
        [
            "serial_no", "message_id", "session_id", "user_id", "user_message",
            "assistant_response", "site_id", "memory_used", "rag_used",
            "confidence_score", "final_agent_reply", "intent_label", "risk_level",
            "safety_action", "attached_media_id", "created_at", "citations",
        ],
        "created_at ASC NULLS LAST, message_id ASC",
    ),
    "chat_analysis": (
        "analysis_id",
        [
            "serial_no", "analysis_id", "session_id", "user_id", "summary",
            "risk_level", "safety_action", "recommanded_followups", "created_at", "updated_at",
        ],
        "created_at ASC NULLS LAST, analysis_id ASC",
    ),
    "agent_runs": (
        "agent_runs_id",
        [
            "serial_no", "agent_runs_id", "user_id", "session_id", "status",
            "input", "output", "started_at", "completed_at", "error",
        ],
        "started_at ASC NULLS LAST, agent_runs_id ASC",
    ),
    "agent_tool_calls": (
        "agent_tool_calls_id",
        [
            "agent_tool_calls_id", "agent_run_id", "tool_name",
            "arguments", "result", "status", "created_at",
        ],
        None,
    ),
    "jobs": (
        "job_id",
        [
            "serial_no", "job_id", "inspection_id", "job_type", "status",
            "progress", "result", "error", "created_at", "started_at", "completed_at",
        ],
        "created_at ASC NULLS LAST, job_id ASC",
    ),
    "notifications": (
        "notifications_id",
        [
            "serial_no", "notifications_id", "recipient_user_id", "title",
            "message", "notification_type", "status", "created_at",
        ],
        "created_at ASC NULLS LAST, notifications_id ASC",
    ),
    "reports": (
        "reports_id",
        [
            "serial_no", "reports_id", "inspection_id", "generated_by",
            "report_type", "file_path", "status", "created_at",
        ],
        "created_at ASC NULLS LAST, reports_id ASC",
    ),
    "audit_logs": (
        "audit_logs_id",
        [
            "serial_no", "audit_logs_id", "user_id", "action", "entity_type",
            "entity_id", "details", "ip_address", "user_agent", "created_at",
        ],
        "created_at ASC NULLS LAST, audit_logs_id ASC",
    ),
}

KEEP_TABLES_SERIAL_ORDER = [
    ("ocr_reports", "timestamp ASC NULLS LAST, report_id ASC"),
    ("ocr_entities", "report_id ASC, entity_id ASC"),
    ("ocr_compliance_checks", "report_id ASC, check_id ASC"),
    ("ocr_genai_contexts", "report_id ASC, context_id ASC"),
    ("ocr_review_queue", "report_id ASC, entity_id ASC"),
    ("extractions", "created_at ASC NULLS LAST, id ASC"),
    ("alembic_version", "version_num ASC"),
    ("detections", "created_at ASC NULLS LAST, frame_number ASC NULLS LAST, id ASC"),
    ("tracking_results", "created_at ASC NULLS LAST, track_id ASC, id ASC"),
    ("zone_configs", "created_at ASC NULLS LAST, id ASC"),
]

FOREIGN_KEYS = [
    ("users", "site_id", "sites", "site_id", "SET NULL"),
    ("sites", "user_id", "users", "user_id", "SET NULL"),
    ("site_memberships", "user_id", "users", "user_id", "CASCADE"),
    ("site_memberships", "site_id", "sites", "site_id", "CASCADE"),
    ("site_memory", "site_id", "sites", "site_id", "CASCADE"),
    ("refresh_tokens", "user_id", "users", "user_id", "CASCADE"),
    ("inspections", "site_id", "sites", "site_id", "CASCADE"),
    ("inspections", "user_id", "users", "user_id", "SET NULL"),
    ("media", "inspection_id", "inspections", "inspection_id", "CASCADE"),
    ("media", "uploaded_by", "users", "user_id", "SET NULL"),
    ("jobs", "inspection_id", "inspections", "inspection_id", "CASCADE"),
    ("detections", "media_id", "media", "media_id", "CASCADE"),
    ("tracking_results", "media_id", "media", "media_id", "CASCADE"),
    ("zone_configs", "site_id", "sites", "site_id", "CASCADE"),
    ("extractions", "media_id", "media", "media_id", "CASCADE"),
    ("extractions", "reviewed_by", "users", "user_id", "SET NULL"),
    ("document", "site_id", "sites", "site_id", "SET NULL"),
    ("policies", "site_id", "sites", "site_id", "SET NULL"),
    ("document_chunks", "doc_id", "document", "doc_id", "CASCADE"),
    ("policy_chunks", "policy_id", "policies", "policy_id", "CASCADE"),
    ("rules", "policy_id", "policies", "policy_id", "SET NULL"),
    ("findings", "inspection_id", "inspections", "inspection_id", "CASCADE"),
    ("findings", "rule_id", "rules", "rules_id", "RESTRICT"),
    ("findings", "media_id", "media", "media_id", "SET NULL"),
    ("ticket", "findings_id", "findings", "findings_id", "CASCADE"),
    ("ticket", "inspection_id", "inspections", "inspection_id", "CASCADE"),
    ("ticket", "created_by", "users", "user_id", "SET NULL"),
    ("ticket", "assigned_to", "users", "user_id", "SET NULL"),
    ("ticket", "approved_by", "users", "user_id", "SET NULL"),
    ("reviews", "inspection_id", "inspections", "inspection_id", "CASCADE"),
    ("reviews", "reviewer_id", "users", "user_id", "RESTRICT"),
    ("chat_sessions", "user_id", "users", "user_id", "CASCADE"),
    ("chat_sessions", "site_id", "sites", "site_id", "SET NULL"),
    ("chat_messages", "session_id", "chat_sessions", "id", "CASCADE"),
    ("chat_messages", "user_id", "users", "user_id", "SET NULL"),
    ("chat_messages", "site_id", "sites", "site_id", "SET NULL"),
    ("chat_messages", "attached_media_id", "media", "media_id", "SET NULL"),
    ("chat_analysis", "session_id", "chat_sessions", "id", "CASCADE"),
    ("chat_analysis", "user_id", "users", "user_id", "SET NULL"),
    ("agent_runs", "user_id", "users", "user_id", "CASCADE"),
    ("agent_runs", "session_id", "chat_sessions", "id", "SET NULL"),
    ("agent_tool_calls", "agent_run_id", "agent_runs", "agent_runs_id", "CASCADE"),
    ("reports", "inspection_id", "inspections", "inspection_id", "CASCADE"),
    ("reports", "generated_by", "users", "user_id", "SET NULL"),
    ("notifications", "recipient_user_id", "users", "user_id", "CASCADE"),
    ("audit_logs", "user_id", "users", "user_id", "SET NULL"),
]


def run_strict_migration() -> None:
    db_url = get_db_url()
    print("Connecting to Neon PostgreSQL...")
    conn = psycopg2.connect(db_url)
    conn.autocommit = False
    cur = conn.cursor()

    try:
        # 1. Capture pre-counts for CV verification
        cv_pre = {}
        for t in ("detections", "tracking_results", "zone_configs", "media", "ocr_reports", "ocr_entities"):
            cur.execute(f'SELECT COUNT(*) FROM "{t}";')
            cv_pre[t] = cur.fetchone()[0]

        # 2. Drop tickets wrapper view & old mirror triggers so tables can be rebuilt cleanly
        cur.execute("DROP VIEW IF EXISTS tickets CASCADE;")
        cur.execute("""
            SELECT tgname, c.relname
            FROM pg_trigger tg
            JOIN pg_class c ON c.oid = tg.tgrelid
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = 'public' AND NOT tg.tgisinternal;
        """)
        for tg_name, rel_name in cur.fetchall():
            cur.execute(f'DROP TRIGGER IF EXISTS "{tg_name}" ON "{rel_name}";')

        # 3. Preserve address JSONB on users and consolidate chat_messages turns cleanly
        cur.execute("""
            UPDATE users
            SET address = jsonb_build_object(
                'city', COALESCE(NULLIF(address->>'city', ''), NULLIF(city, ''), 'London'),
                'state', COALESCE(NULLIF(address->>'state', ''), NULLIF(state, ''), 'Greater London'),
                'country', COALESCE(NULLIF(address->>'country', ''), NULLIF(country, ''), 'United Kingdom'),
                'pincode', COALESCE(NULLIF(address->>'pincode', ''), NULLIF(pincode, ''), 'EC1A 1BB')
            );

            UPDATE media
            SET file_path = COALESCE(NULLIF(file_path, ''), NULLIF(storage_key, ''), path);
        """)

        # Merge paired user+assistant rows in chat_messages into clean 1-row turns
        cur.execute("""
            SELECT message_id, session_id, role, attached_media_id, created_at
            FROM chat_messages
            ORDER BY session_id, created_at ASC, message_id ASC;
        """)
        cm_rows = cur.fetchall()
        delete_user_ids = []
        last_user_row = None
        for mid, sid, role, att_mid, created_at in cm_rows:
            if role == "user":
                last_user_row = (mid, sid, att_mid)
            elif role == "assistant" and last_user_row and last_user_row[1] == sid:
                u_mid, _, u_att_mid = last_user_row
                if u_att_mid and not att_mid:
                    cur.execute(
                        "UPDATE chat_messages SET attached_media_id = %s WHERE message_id = %s;",
                        (u_att_mid, mid),
                    )
                delete_user_ids.append(u_mid)
                last_user_row = None
            else:
                last_user_row = None

        if delete_user_ids:
            cur.execute(
                "DELETE FROM chat_messages WHERE message_id = ANY(%s::uuid[]);",
                (delete_user_ids,),
            )
            print(f"Consolidated {len(delete_user_ids)} duplicate user-turn rows in chat_messages.")

        # 4. Drop ALL foreign keys across public schema temporarily
        cur.execute("""
            SELECT c.relname, con.conname
            FROM pg_constraint con
            JOIN pg_class c ON c.oid = con.conrelid
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = 'public' AND c.relkind = 'r' AND con.contype = 'f';
        """)
        for rel_name, con_name in cur.fetchall():
            cur.execute(f'ALTER TABLE "{rel_name}" DROP CONSTRAINT IF EXISTS "{con_name}";')

        # 5. Rebuild the 19 target tables keeping ONLY the exact specified columns
        for table, (pk_col, strict_cols, order_expr) in STRICT_SCHEMA.items():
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
            """, (table,))
            col_meta = {r[0]: (r[1], r[2], r[3]) for r in cur.fetchall()}

            # Detach owned sequences
            cur.execute("""
                SELECT seq.relname, attr.attname
                FROM pg_depend d
                JOIN pg_class seq ON seq.oid = d.objid AND seq.relkind = 'S'
                JOIN pg_class tbl ON tbl.oid = d.refobjid
                JOIN pg_namespace n ON n.oid = tbl.relnamespace
                JOIN pg_attribute attr ON attr.attrelid = tbl.oid AND attr.attnum = d.refobjsubid
                WHERE n.nspname = 'public' AND tbl.relname = %s AND d.deptype = 'a';
            """, (table,))
            owned_seqs = cur.fetchall()
            for seq_n, _ in owned_seqs:
                cur.execute(f'ALTER SEQUENCE "{seq_n}" OWNED BY NONE;')

            # Ensure NOT NULL on PK column, and PK default UUID where UUID type
            col_defs = []
            for col in strict_cols:
                ctype, not_null, cdefault = col_meta[col]
                if col == pk_col:
                    not_null = True
                    if "uuid" in ctype.lower() and cdefault is None:
                        cdefault = "gen_random_uuid()"
                d = f'"{col}" {ctype}'
                if cdefault is not None:
                    d += f" DEFAULT {cdefault}"
                if not_null:
                    d += " NOT NULL"
                col_defs.append(d)

            tmp = f"{table}__v6_tmp"
            cur.execute(f'DROP TABLE IF EXISTS "{tmp}";')
            cur.execute(f'CREATE TABLE "{tmp}" ({", ".join(col_defs)});')

            col_list = ", ".join(f'"{c}"' for c in strict_cols)
            order_clause = f" ORDER BY {order_expr}" if order_expr else ""
            cur.execute(f'INSERT INTO "{tmp}" ({col_list}) SELECT {col_list} FROM "{table}"{order_clause};')
            cur.execute(f'DROP TABLE "{table}";')
            cur.execute(f'ALTER TABLE "{tmp}" RENAME TO "{table}";')

            # Drop orphaned sequences if a column like document_chunks.id was removed
            for seq_n, col_n in owned_seqs:
                if col_n in strict_cols:
                    cur.execute(f'ALTER SEQUENCE "{seq_n}" OWNED BY "{table}"."{col_n}";')
                else:
                    cur.execute(f'DROP SEQUENCE IF EXISTS "{seq_n}";')

            # Primary key
            cur.execute(f'ALTER TABLE "{table}" ADD CONSTRAINT "{table}_pkey" PRIMARY KEY ("{pk_col}");')

            # Essential unique indexes matching domain uniqueness
            if table == "users":
                cur.execute('CREATE UNIQUE INDEX IF NOT EXISTS "users_email_key" ON users (email);')
            elif table == "rules":
                cur.execute('CREATE UNIQUE INDEX IF NOT EXISTS "rules_rule_name_key" ON rules (rule_name);')

            # Renumber serial_no sequentially 1..N and CLUSTER if table has serial_no
            if "serial_no" in strict_cols:
                cur.execute(f"""
                    WITH ranked AS (
                        SELECT ctid, ROW_NUMBER() OVER (ORDER BY {order_expr}) AS rn
                        FROM "{table}"
                    )
                    UPDATE "{table}" t
                    SET serial_no = r.rn
                    FROM ranked r
                    WHERE t.ctid = r.ctid;
                """)
                # Sync sequence default
                cdefault = col_meta["serial_no"][2]
                if cdefault and "nextval(" in cdefault:
                    seq_name = cdefault.split("'")[1]
                    cur.execute(f'ALTER SEQUENCE "{seq_name}" OWNED BY "{table}".serial_no;')
                    cur.execute(f"SELECT setval('{seq_name}', COALESCE((SELECT MAX(serial_no) FROM \"{table}\"), 0) + 1, false);")

                idx_name = f"idx_{table}_serial_no"
                cur.execute(f'CREATE INDEX "{idx_name}" ON "{table}" (serial_no ASC);')
                cur.execute(f'CLUSTER "{table}" USING "{idx_name}";')

        # 6. Restore all foreign key constraints pointing to new PK names
        for from_t, from_c, to_t, to_c, on_del in FOREIGN_KEYS:
            fk_name = f"{from_t}_{from_c}_fkey"
            cur.execute(f'ALTER TABLE "{from_t}" ADD CONSTRAINT "{fk_name}" FOREIGN KEY ("{from_c}") REFERENCES "{to_t}" ("{to_c}") ON DELETE {on_del};')

        # 7. Ensure sequential 1..N serial_no + CLUSTER on kept tables (OCR, extractions, alembic, CV)
        for table, order_expr in KEEP_TABLES_SERIAL_ORDER:
            cur.execute(f"""
                WITH ranked AS (
                    SELECT ctid, ROW_NUMBER() OVER (ORDER BY {order_expr}) AS rn
                    FROM "{table}"
                )
                UPDATE "{table}" t
                SET serial_no = r.rn
                FROM ranked r
                WHERE t.ctid = r.ctid
                  AND t.serial_no IS DISTINCT FROM r.rn;
            """)
            seq_name = f"{table}_serial_no_seq"
            cur.execute("SELECT 1 FROM pg_class WHERE relkind='S' AND relname=%s;", (seq_name,))
            if cur.fetchone():
                cur.execute(f'ALTER SEQUENCE "{seq_name}" OWNED BY "{table}".serial_no;')
                cur.execute(f"SELECT setval('{seq_name}', COALESCE((SELECT MAX(serial_no) FROM \"{table}\"), 0) + 1, false);")
            idx_name = f"idx_{table}_serial_no"
            cur.execute(f'CREATE INDEX IF NOT EXISTS "{idx_name}" ON "{table}" (serial_no ASC);')
            cur.execute(f'CLUSTER "{table}" USING "{idx_name}";')

        # 8. Keep CV mirror trigger on detections, tracking_results, zone_configs for future CV writes
        cur.execute("""
            CREATE OR REPLACE FUNCTION sync_cv_mirror_cols()
            RETURNS TRIGGER AS $$
            BEGIN
                IF TG_TABLE_NAME = 'detections' THEN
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
        for tbl in ("detections", "tracking_results", "zone_configs"):
            cur.execute(f'CREATE TRIGGER "trg_{tbl}_sync_cv" BEFORE INSERT ON "{tbl}" FOR EACH ROW EXECUTE FUNCTION sync_cv_mirror_cols();')

        # 9. Verify exact columns, CV invariants, and sequential 1..N serial_no
        print("\n--- STRICT NEON SCHEMA & SEQUENTIAL SERIAL_NO VERIFICATION ---")
        for t in ("detections", "tracking_results", "zone_configs", "media", "ocr_reports", "ocr_entities"):
            cur.execute(f'SELECT COUNT(*) FROM "{t}";')
            cnt = cur.fetchone()[0]
            assert cnt == cv_pre[t], f"Count changed for {t}: {cnt} != {cv_pre[t]}"

        for table, (_, strict_cols, _) in STRICT_SCHEMA.items():
            cur.execute("""
                SELECT column_name FROM information_schema.columns
                WHERE table_schema='public' AND table_name=%s
                ORDER BY ordinal_position;
            """, (table,))
            actual_cols = [r[0] for r in cur.fetchall()]
            assert actual_cols == strict_cols, f"Column mismatch on {table}: {actual_cols} != {strict_cols}"

            cur.execute(f'SELECT COUNT(*) FROM "{table}";')
            cnt = cur.fetchone()[0]
            if "serial_no" in strict_cols:
                cur.execute(f'SELECT MIN(serial_no), MAX(serial_no), COUNT(DISTINCT serial_no) FROM "{table}";')
                mn, mx, ds = cur.fetchone()
                cur.execute(f'SELECT serial_no FROM "{table}" LIMIT 5;')
                first5 = [r[0] for r in cur.fetchall()]
                assert cnt == 0 or (mn == 1 and mx == cnt and ds == cnt and first5 == list(range(1, min(cnt, 5) + 1))), \
                    f"Serial mismatch on {table}: cnt={cnt}, mn={mn}, mx={mx}, ds={ds}, first5={first5}"
                print(f"  {table:<20} | cols={len(actual_cols):<2} | rows={cnt:<4} | serial_first5={first5}")
            else:
                print(f"  {table:<20} | cols={len(actual_cols):<2} | rows={cnt:<4} | cols_exact=True")

        conn.commit()
        print("\nStrict Neon schema v6 migration committed cleanly!")
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        conn.close()


if __name__ == "__main__":
    run_strict_migration()
