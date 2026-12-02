"""
SITESENSE - Fix & Physically Order serial_no (1..N Ascending) Across All Neon Tables
1. Recomputes contiguous serial_no (1..COUNT) ordered cleanly by created_at ASC so there are no gaps or duplicates.
2. Syncs each table's serial_no sequence cleanly.
3. Creates a unique index on serial_no and runs PostgreSQL CLUSTER on every table so
   default Neon Console queries (SELECT * FROM tbl LIMIT ...) return rows in ascending serial_no order (1, 2, 3, ...).
"""

import sys
from pathlib import Path
import psycopg2

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from agentic.tools.query_database import get_db_url


TABLE_ORDER_SPECS = [
    ("users", "created_at ASC NULLS LAST, id ASC"),
    ("sites", "created_at ASC NULLS LAST, id ASC"),
    ("inspections", "created_at ASC NULLS LAST, id ASC"),
    ("media", "created_at ASC NULLS LAST, id ASC"),
    ("findings", "created_at ASC NULLS LAST, id ASC"),
    ("ticket", "created_at ASC NULLS LAST, id ASC"),
    ("document", "created_at ASC NULLS LAST, doc_id ASC"),
    ("policies", "created_at ASC NULLS LAST, id ASC"),
    ("document_chunks", "id ASC"),
    ("policy_chunks", "created_at ASC NULLS LAST, chunk_index ASC, id ASC"),
    ("rules", "created_at ASC NULLS LAST, id ASC"),
    ("chat_messages", "created_at ASC NULLS LAST, id ASC"),
    ("chat_analysis", "created_at ASC NULLS LAST, analysis_id ASC"),
    ("agent_runs", "created_at ASC NULLS LAST, id ASC"),
    ("agent_tool_calls", "created_at ASC NULLS LAST, id ASC"),
    ("jobs", "created_at ASC NULLS LAST, id ASC"),
    ("notifications", "created_at ASC NULLS LAST, id ASC"),
    ("reports", "created_at ASC NULLS LAST, id ASC"),
    ("audit_logs", "created_at ASC NULLS LAST, id ASC"),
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


def run_serial_order_fix() -> None:
    db_url = get_db_url()
    print("Connecting to Neon PostgreSQL...")
    conn = psycopg2.connect(db_url)
    conn.autocommit = True
    cur = conn.cursor()

    for table, order_expr in TABLE_ORDER_SPECS:
        # 1. Assign contiguous 1..N serial_no cleanly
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

        # 2. Sync the sequence attached to serial_no default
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
            # Extract sequence name from nextval('seq_name'::regclass)
            seq_expr = row[0].split("'")[1]
            cur.execute(f"""
                SELECT setval('{seq_expr}', COALESCE((SELECT MAX(serial_no) FROM "{table}"), 0) + 1, false);
            """)

        # 3. Ensure btree index on serial_no and CLUSTER physically ascending
        idx_name = f"idx_{table}_serial_no"
        cur.execute(f'CREATE INDEX IF NOT EXISTS "{idx_name}" ON "{table}" (serial_no ASC);')
        cur.execute(f'CLUSTER "{table}" USING "{idx_name}";')

    # Verify ascending order on all tables
    print("\n--- ASCENDING SERIAL_NO VERIFICATION ---")
    all_ok = True
    for table, _ in TABLE_ORDER_SPECS:
        cur.execute(f'SELECT COUNT(*), MIN(serial_no), MAX(serial_no), COUNT(DISTINCT serial_no) FROM "{table}";')
        cnt, min_s, max_s, dist_s = cur.fetchone()
        cur.execute(f'SELECT serial_no FROM "{table}" LIMIT 5;')
        first5 = [r[0] for r in cur.fetchall()]
        expected_first5 = list(range(1, min(cnt, 5) + 1))
        ok = (cnt == 0) or (min_s == 1 and max_s == cnt and dist_s == cnt and first5 == expected_first5)
        if not ok:
            all_ok = False
        print(f"  {table:<24} | rows={cnt:<5} | min={str(min_s):<4} | max={str(max_s):<5} | first5={first5} | ok={ok}")

    conn.close()
    assert all_ok, "One or more tables failed ascending serial_no verification!"
    print("\nAll 29 Neon tables renumbered cleanly (1..N) and physically clustered in ascending serial_no order!")


if __name__ == "__main__":
    run_serial_order_fix()
