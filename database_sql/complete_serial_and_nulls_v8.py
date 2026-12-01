"""
SITESENSE - Neon Schema v8:
1. Adds serial_no (column #1, sequential 1..N, PRIMARY KEY, CLUSTERed ascending) to the
   remaining 6 tables: agent_tool_calls, chat_sessions, refresh_tokens, reviews,
   site_memberships, and site_memory.
2. Replaces synthetic placeholder values (fake 'Direct Site Manager', 'Unspecified',
   '+1-555-0199', 'London / E1 6AN / EC1A 1BB', 'Routine compliance verification audit.',
   empty string summaries, pass_rate on unexecuted queued/pending inspections, etc.)
   with proper NULL values when real data is not available, and drops synthetic column DEFAULTs.
"""

import sys
from pathlib import Path
import psycopg2

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from agentic.tools.query_database import get_db_url


REMAINING_TABLES = [
    ("agent_tool_calls", "agent_tool_calls_id", "created_at ASC NULLS LAST, agent_tool_calls_id ASC"),
    ("chat_sessions", "id", "created_at ASC NULLS LAST, id ASC"),
    ("refresh_tokens", "id", "created_at ASC NULLS LAST, id ASC"),
    ("reviews", "id", "created_at ASC NULLS LAST, id ASC"),
    ("site_memberships", "id", "created_at ASC NULLS LAST, id ASC"),
    ("site_memory", "id", "updated_at ASC NULLS LAST, id ASC"),
]


def run_v8_migration() -> None:
    db_url = get_db_url()
    print("Connecting to Neon PostgreSQL...")
    conn = psycopg2.connect(db_url)
    conn.autocommit = False
    cur = conn.cursor()

    try:
        # 1. Capture & temporarily drop FKs referencing or on REMAINING_TABLES
        target_names = [t for t, _, _ in REMAINING_TABLES]
        cur.execute("""
            SELECT con.conrelid::regclass::text AS from_table,
                   con.conname,
                   pg_catalog.pg_get_constraintdef(con.oid, true) AS con_def
            FROM pg_constraint con
            JOIN pg_class c ON c.oid = con.conrelid
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = 'public' AND con.contype = 'f'
              AND (c.relname = ANY(%s) OR con.confrelid::regclass::text = ANY(%s));
        """, (target_names, target_names))
        affected_fks = cur.fetchall()
        for from_t, con_name, _ in affected_fks:
            cur.execute(f'ALTER TABLE {from_t} DROP CONSTRAINT IF EXISTS "{con_name}";')

        # 2. Rebuild each of the 6 remaining tables with serial_no FIRST (1..N) and PK = serial_no
        for table, uuid_col, order_expr in REMAINING_TABLES:
            seq_name = f"{table}_serial_no_seq"
            cur.execute(f"CREATE SEQUENCE IF NOT EXISTS {seq_name};")

            # Capture existing columns, types, not_null, defaults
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
            existing_cols = cur.fetchall()

            # Capture constraints (non-FK) and non-constraint indexes
            cur.execute("""
                SELECT con.conname, con.contype, pg_catalog.pg_get_constraintdef(con.oid, true)
                FROM pg_constraint con
                JOIN pg_class c ON c.oid = con.conrelid
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = 'public' AND c.relname = %s AND con.contype IN ('u', 'c');
            """, (table,))
            other_cons = cur.fetchall()

            cur.execute("""
                SELECT i.indexname, i.indexdef
                FROM pg_indexes i
                WHERE i.schemaname = 'public' AND i.tablename = %s
                  AND NOT EXISTS (
                      SELECT 1 FROM pg_constraint con
                      JOIN pg_class c ON c.oid = con.conrelid
                      JOIN pg_namespace n ON n.oid = c.relnamespace
                      WHERE n.nspname = 'public' AND c.relname = i.tablename AND con.conname = i.indexname
                  );
            """, (table,))
            extra_indexes = cur.fetchall()

            col_defs = [f'"serial_no" INTEGER NOT NULL DEFAULT nextval(\'{seq_name}\')']
            copy_cols = []
            for cname, ctype, not_null, cdefault in existing_cols:
                if cname == "serial_no":
                    continue
                d = f'"{cname}" {ctype}'
                if cdefault is not None:
                    d += f" DEFAULT {cdefault}"
                if not_null:
                    d += " NOT NULL"
                col_defs.append(d)
                copy_cols.append(cname)

            tmp = f"{table}__v8_tmp"
            cur.execute(f'DROP TABLE IF EXISTS "{tmp}";')
            cur.execute(f'CREATE TABLE "{tmp}" ({", ".join(col_defs)});')

            col_csv = ", ".join(f'"{c}"' for c in copy_cols)
            cur.execute(
                f'INSERT INTO "{tmp}" ("serial_no", {col_csv}) '
                f'SELECT ROW_NUMBER() OVER (ORDER BY {order_expr}), {col_csv} '
                f'FROM "{table}" ORDER BY {order_expr};'
            )

            cur.execute(f'DROP TABLE "{table}";')
            cur.execute(f'ALTER TABLE "{tmp}" RENAME TO "{table}";')
            cur.execute(f'ALTER SEQUENCE "{seq_name}" OWNED BY "{table}".serial_no;')
            cur.execute(f"SELECT setval('{seq_name}', COALESCE((SELECT MAX(serial_no) FROM \"{table}\"), 0) + 1, false);")

            # UNIQUE on uuid_col, PRIMARY KEY on serial_no
            uq_name = f"{table}_{uuid_col}_key"
            cur.execute(f'ALTER TABLE "{table}" ADD CONSTRAINT "{uq_name}" UNIQUE ("{uuid_col}");')
            cur.execute(f'ALTER TABLE "{table}" ADD CONSTRAINT "{table}_pkey" PRIMARY KEY (serial_no);')

            for con_name, _, con_def in other_cons:
                cur.execute(f'ALTER TABLE "{table}" ADD CONSTRAINT "{con_name}" {con_def};')
            for _, idx_def in extra_indexes:
                cur.execute(idx_def + ";")

            cur.execute(f'CLUSTER "{table}" USING "{table}_pkey";')

        # 3. Restore FKs
        for from_t, con_name, con_def in affected_fks:
            cur.execute(f'ALTER TABLE {from_t} ADD CONSTRAINT "{con_name}" {con_def};')

        # 4. Null out synthetic placeholder values where real data is unavailable + drop synthetic defaults
        cur.execute("""
            -- users
            ALTER TABLE users ALTER COLUMN supervision DROP DEFAULT;
            ALTER TABLE users ALTER COLUMN gender DROP DEFAULT;
            ALTER TABLE users ALTER COLUMN phone_number DROP DEFAULT;
            ALTER TABLE users ALTER COLUMN address DROP DEFAULT;
            UPDATE users SET supervision = NULL WHERE supervision = 'Direct Site Manager';
            UPDATE users SET gender = NULL WHERE gender = 'Unspecified';
            UPDATE users SET phone_number = NULL WHERE phone_number = '+1-555-0199';
            UPDATE users
            SET address = NULL
            WHERE address = '{"city": "London", "state": "Greater London", "country": "United Kingdom", "pincode": "EC1A 1BB"}'::jsonb;

            -- sites
            ALTER TABLE sites ALTER COLUMN city DROP DEFAULT;
            ALTER TABLE sites ALTER COLUMN state DROP DEFAULT;
            ALTER TABLE sites ALTER COLUMN country DROP DEFAULT;
            ALTER TABLE sites ALTER COLUMN pincode DROP DEFAULT;
            UPDATE sites
            SET city = NULL, state = NULL, country = NULL, pincode = NULL
            WHERE city = 'London' AND state = 'Greater London' AND country = 'United Kingdom' AND pincode = 'E1 6AN';

            -- inspections
            ALTER TABLE inspections ALTER COLUMN comments DROP DEFAULT;
            UPDATE inspections SET comments = NULL WHERE comments = 'Routine compliance verification audit.';
            UPDATE inspections SET summary = NULL WHERE TRIM(COALESCE(summary, '')) = '';
            UPDATE inspections SET pass_rate = NULL WHERE status IN ('queued', 'pending') AND pass_rate = 100.0;

            -- media
            UPDATE media SET file_name = NULL WHERE file_name = 'media_file';

            -- ticket
            UPDATE ticket SET resolution_notes = NULL
            WHERE resolution_notes = 'Pending human approval and remediation assignment.';

            -- detections (keep CV data intact, null timestamp_seconds when frame_number is NULL/0 for still images)
            UPDATE detections d
            SET frame_number = NULL, timestamp_seconds = NULL
            FROM media m
            WHERE d.media_id = m.media_id
              AND m.media_type = 'image'
              AND COALESCE(d.frame_number, 0) = 0;
        """)

        # 5. Verify ALL tables in public schema have serial_no as column #1 and sequential 1..N
        cur.execute("""
            SELECT table_name FROM information_schema.tables
            WHERE table_schema = 'public' AND table_type = 'BASE TABLE'
            ORDER BY table_name;
        """)
        all_tables = [r[0] for r in cur.fetchall()]
        print("\n--- ALL NEON TABLES SERIAL_NO VERIFICATION ---")
        for t in all_tables:
            cur.execute("""
                SELECT column_name FROM information_schema.columns
                WHERE table_schema='public' AND table_name=%s
                ORDER BY ordinal_position LIMIT 1;
            """, (t,))
            first_col = cur.fetchone()[0]
            assert first_col == "serial_no", f"{t} first column is {first_col}, expected serial_no"
            cur.execute(f'SELECT COUNT(*), MIN(serial_no), MAX(serial_no) FROM "{t}";')
            cnt, mn, mx = cur.fetchone()
            assert cnt == 0 or (mn == 1 and mx == cnt), f"{t} serial_no out of sequence: cnt={cnt}, mn={mn}, mx={mx}"
            print(f"  {t:<24} | col1={first_col:<10} | rows={cnt:<5} | range={mn}..{mx}")

        conn.commit()
        print("\nAll Neon tables now have serial_no (1..N, col #1) and unavailable fields set to NULL!")
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        conn.close()


if __name__ == "__main__":
    run_v8_migration()
