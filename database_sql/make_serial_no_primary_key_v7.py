"""
SITESENSE - Neon Schema v7: Promote serial_no to PRIMARY KEY (Keeping UUID UNIQUE + All FKs)
Neon Console's Data browser sorts every table by its PRIMARY KEY ascending by default.
Because the previous PKs were random UUIDs, Neon displayed rows sorted alphabetically by UUID
(scrambling serial_no in the UI).
This migration cleanly sets PRIMARY KEY (serial_no) and UNIQUE (<entity_id>) on all 28 tables
with serial_no, keeping all foreign keys, sequences, triggers, and CV/OCR rows intact.
"""

import sys
from pathlib import Path
import psycopg2

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from agentic.tools.query_database import get_db_url


# Table -> (current_pk_col, order_expr_for_serial_no)
TABLES_TO_PK_SERIAL = [
    ("users", "user_id", "created_at ASC NULLS LAST, user_id ASC"),
    ("sites", "site_id", "created_at ASC NULLS LAST, site_id ASC"),
    ("inspections", "inspection_id", "created_at ASC NULLS LAST, inspection_id ASC"),
    ("media", "media_id", "created_at ASC NULLS LAST, media_id ASC"),
    ("findings", "findings_id", "created_at ASC NULLS LAST, findings_id ASC"),
    ("ticket", "ticket_id", "created_at ASC NULLS LAST, ticket_id ASC"),
    ("document", "doc_id", "created_at ASC NULLS LAST, doc_id ASC"),
    ("policies", "policy_id", "created_at ASC NULLS LAST, policy_id ASC"),
    ("document_chunks", "doc_chunk_id", "doc_id ASC, page_number ASC NULLS LAST, doc_index ASC NULLS LAST, doc_chunk_id ASC"),
    ("policy_chunks", "policy_chunk_id", "created_at ASC NULLS LAST, page_number ASC NULLS LAST, chunk_index ASC NULLS LAST, policy_chunk_id ASC"),
    ("rules", "rules_id", "created_at ASC NULLS LAST, rules_id ASC"),
    ("chat_messages", "message_id", "created_at ASC NULLS LAST, message_id ASC"),
    ("chat_analysis", "analysis_id", "created_at ASC NULLS LAST, analysis_id ASC"),
    ("agent_runs", "agent_runs_id", "started_at ASC NULLS LAST, agent_runs_id ASC"),
    ("jobs", "job_id", "created_at ASC NULLS LAST, job_id ASC"),
    ("notifications", "notifications_id", "created_at ASC NULLS LAST, notifications_id ASC"),
    ("reports", "reports_id", "created_at ASC NULLS LAST, reports_id ASC"),
    ("audit_logs", "audit_logs_id", "created_at ASC NULLS LAST, audit_logs_id ASC"),
    ("ocr_reports", "report_id", "timestamp ASC NULLS LAST, report_id ASC"),
    ("ocr_entities", "entity_id", "report_id ASC, entity_id ASC"),
    ("ocr_compliance_checks", "check_id", "report_id ASC, check_id ASC"),
    ("ocr_genai_contexts", "context_id", "report_id ASC, context_id ASC"),
    ("ocr_review_queue", "entity_id", "report_id ASC, entity_id ASC"),
    ("extractions", "id", "created_at ASC NULLS LAST, id ASC"),
    ("alembic_version", "version_num", "version_num ASC"),
    ("detections", "id", "created_at ASC NULLS LAST, frame_number ASC NULLS LAST, id ASC"),
    ("tracking_results", "id", "created_at ASC NULLS LAST, track_id ASC, id ASC"),
    ("zone_configs", "id", "created_at ASC NULLS LAST, id ASC"),
]


def run_pk_migration() -> None:
    db_url = get_db_url()
    print("Connecting to Neon PostgreSQL...")
    conn = psycopg2.connect(db_url)
    conn.autocommit = False
    cur = conn.cursor()

    try:
        # 1. Capture all foreign keys across public schema so we can swap PK -> UNIQUE safely
        cur.execute("""
            SELECT c.relname AS from_table,
                   con.conname AS con_name,
                   pg_catalog.pg_get_constraintdef(con.oid, true) AS con_def
            FROM pg_constraint con
            JOIN pg_class c ON c.oid = con.conrelid
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = 'public' AND c.relkind = 'r' AND con.contype = 'f';
        """)
        fks = cur.fetchall()

        for from_t, con_name, _ in fks:
            cur.execute(f'ALTER TABLE "{from_t}" DROP CONSTRAINT IF EXISTS "{con_name}";')

        # 2. Swap PK on each table: UNIQUE on uuid_col, PRIMARY KEY on serial_no
        for table, uuid_col, order_expr in TABLES_TO_PK_SERIAL:
            # Ensure sequential 1..N serial_no values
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
            cur.execute(f'ALTER TABLE "{table}" ALTER COLUMN serial_no SET NOT NULL;')

            # Drop current primary key constraint
            cur.execute("""
                SELECT con.conname
                FROM pg_constraint con
                JOIN pg_class c ON c.oid = con.conrelid
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = 'public' AND c.relname = %s AND con.contype = 'p';
            """, (table,))
            for (pk_name,) in cur.fetchall():
                cur.execute(f'ALTER TABLE "{table}" DROP CONSTRAINT "{pk_name}";')

            # Add UNIQUE constraint on uuid_col so FKs remain valid
            uq_name = f"{table}_{uuid_col}_key"
            cur.execute(f'ALTER TABLE "{table}" DROP CONSTRAINT IF EXISTS "{uq_name}";')
            cur.execute(f'ALTER TABLE "{table}" ADD CONSTRAINT "{uq_name}" UNIQUE ("{uuid_col}");')

            # Promote serial_no to PRIMARY KEY
            cur.execute(f'DROP INDEX IF EXISTS "idx_{table}_serial_no";')
            cur.execute(f'ALTER TABLE "{table}" ADD CONSTRAINT "{table}_pkey" PRIMARY KEY (serial_no);')

            # Sync sequence
            cur.execute("""
                SELECT pg_catalog.pg_get_expr(ad.adbin, ad.adrelid)
                FROM pg_attribute a
                JOIN pg_class c ON c.oid = a.attrelid
                JOIN pg_namespace n ON n.oid = c.relnamespace
                LEFT JOIN pg_attrdef ad ON ad.adrelid = a.attrelid AND ad.adnum = a.attnum
                WHERE n.nspname = 'public' AND c.relname = %s AND a.attname = 'serial_no';
            """, (table,))
            row = cur.fetchone()
            if row and row[0] and "nextval(" in row[0]:
                seq_name = row[0].split("'")[1]
                cur.execute(f"SELECT setval('{seq_name}', COALESCE((SELECT MAX(serial_no) FROM \"{table}\"), 0) + 1, false);")

            # Cluster physically by serial_no PK
            cur.execute(f'CLUSTER "{table}" USING "{table}_pkey";')

        # 3. Restore all foreign key constraints (now referencing UNIQUE uuid_col)
        for from_t, con_name, con_def in fks:
            cur.execute(f'ALTER TABLE "{from_t}" ADD CONSTRAINT "{con_name}" {con_def};')

        # 4. Verify PK is serial_no on every table and first 5 rows are 1,2,3,4,5
        print("\n--- PRIMARY KEY = SERIAL_NO VERIFICATION ---")
        for table, uuid_col, _ in TABLES_TO_PK_SERIAL:
            cur.execute("""
                SELECT kcu.column_name
                FROM information_schema.table_constraints tc
                JOIN information_schema.key_column_usage kcu
                  ON tc.constraint_name = kcu.constraint_name AND tc.table_schema = kcu.table_schema
                WHERE tc.table_schema = 'public' AND tc.table_name = %s AND tc.constraint_type = 'PRIMARY KEY';
            """, (table,))
            pk_cols = [r[0] for r in cur.fetchall()]
            assert pk_cols == ["serial_no"], f"PK mismatch on {table}: {pk_cols}"

            cur.execute(f'SELECT serial_no FROM "{table}" ORDER BY serial_no ASC LIMIT 5;')
            first5 = [r[0] for r in cur.fetchall()]
            cur.execute(f'SELECT COUNT(*) FROM "{table}";')
            cnt = cur.fetchone()[0]
            assert first5 == list(range(1, min(cnt, 5) + 1)), f"Order mismatch on {table}: {first5}"
            print(f"  {table:<24} | PK={pk_cols[0]:<10} | rows={cnt:<5} | default_sort_first5={first5}")

        conn.commit()
        print("\nAll 28 Neon tables now have PRIMARY KEY (serial_no) with sequential 1, 2, 3... display order!")
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        conn.close()


if __name__ == "__main__":
    run_pk_migration()
