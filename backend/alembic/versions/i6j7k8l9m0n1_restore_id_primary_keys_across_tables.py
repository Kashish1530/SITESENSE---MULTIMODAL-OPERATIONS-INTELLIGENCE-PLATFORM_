"""Restore ID primary keys across all PostgreSQL tables where serial_no was PK."""

from typing import Dict, List, Sequence, Tuple, Union

from alembic import op
import sqlalchemy as sa


revision: str = "i6j7k8l9m0n1"
down_revision: Union[str, None] = "h5i6j7k8l9m0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_TABLE_PRIMARY_KEYS: Tuple[Tuple[str, str], ...] = (
    ("alembic_version", "version_num"),
    ("chat_analysis", "analysis_id"),
    ("chat_messages", "chat_message_id"),
    ("chat_sessions", "session_id"),
    ("companies", "company_id"),
    ("detections", "detection_id"),
    ("document", "doc_id"),
    ("document_chunks", "doc_chunk_id"),
    ("extractions", "id"),
    ("findings", "findings_id"),
    ("inspections", "inspection_id"),
    ("jobs", "job_id"),
    ("media", "media_id"),
    ("notifications", "notifications_id"),
    ("ocr_entities", "entity_id"),
    ("ocr_reports", "report_id"),
    ("policies", "policy_id"),
    ("policy_chunks", "policy_chunk_id"),
    ("refresh_tokens", "id"),
    ("reports", "reports_id"),
    ("reviews", "id"),
    ("rules", "rules_id"),
    ("sites", "site_id"),
    ("ticket", "ticket_id"),
    ("tracking_results", "id"),
    ("users", "user_id"),
    ("zone_configs", "id"),
)


def _swap_pk(bind: sa.Connection, table_name: str, target_pk_col: str, *, require_source_col: str) -> None:
    pk_rows = bind.execute(
        sa.text("""
            SELECT c.conname, ARRAY_AGG(a.attname ORDER BY u.attposition) AS cols
            FROM pg_constraint c
            JOIN pg_class t ON c.conrelid = t.oid
            JOIN pg_namespace n ON t.relnamespace = n.oid
            JOIN UNNEST(c.conkey) WITH ORDINALITY AS u(attnum, attposition) ON true
            JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = u.attnum
            WHERE n.nspname = 'public' AND t.relname = :tbl AND c.contype = 'p'
            GROUP BY c.conname
        """),
        {"tbl": table_name},
    ).all()
    if not pk_rows:
        return
    old_pk_name, pk_cols = pk_rows[0][0], list(pk_rows[0][1] or [])
    if pk_cols == [target_pk_col]:
        return
    if require_source_col not in pk_cols:
        return

    # Ensure target column exists and is non-null
    col_exists = bind.execute(
        sa.text("""
            SELECT 1 FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = :tbl AND column_name = :col
        """),
        {"tbl": table_name, "col": target_pk_col},
    ).first()
    if not col_exists:
        return

    # Capture all incoming FKs referencing public.<table>
    incoming_fks = bind.execute(
        sa.text("""
            SELECT src_t.relname AS src_table,
                   c.conname AS fk_name,
                   pg_get_constraintdef(c.oid) AS fk_def
            FROM pg_constraint c
            JOIN pg_class tgt_t ON c.confrelid = tgt_t.oid
            JOIN pg_namespace tgt_n ON tgt_t.relnamespace = tgt_n.oid
            JOIN pg_class src_t ON c.conrelid = src_t.oid
            WHERE tgt_n.nspname = 'public'
              AND tgt_t.relname = :tbl
              AND c.contype = 'f'
            ORDER BY src_t.relname, c.conname
        """),
        {"tbl": table_name},
    ).all()

    saved_fks: List[Tuple[str, str, str]] = [(r[0], r[1], r[2]) for r in incoming_fks]
    for src_table, fk_name, _ in saved_fks:
        bind.execute(sa.text(f'ALTER TABLE public."{src_table}" DROP CONSTRAINT "{fk_name}"'))

    # Drop any redundant single-column UNIQUE constraint on target_pk_col before promoting it to PK
    uniq_rows = bind.execute(
        sa.text("""
            SELECT c.conname
            FROM pg_constraint c
            JOIN pg_class t ON c.conrelid = t.oid
            JOIN pg_namespace n ON t.relnamespace = n.oid
            JOIN UNNEST(c.conkey) WITH ORDINALITY AS u(attnum, attposition) ON true
            JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = u.attnum
            WHERE n.nspname = 'public' AND t.relname = :tbl AND c.contype = 'u'
            GROUP BY c.conname
            HAVING ARRAY_AGG(a.attname ORDER BY u.attposition) = ARRAY[:col]::name[]
        """),
        {"tbl": table_name, "col": target_pk_col},
    ).all()
    for (uniq_name,) in uniq_rows:
        bind.execute(sa.text(f'ALTER TABLE public."{table_name}" DROP CONSTRAINT "{uniq_name}"'))

    bind.execute(sa.text(f'ALTER TABLE public."{table_name}" DROP CONSTRAINT "{old_pk_name}"'))
    bind.execute(sa.text(f'ALTER TABLE public."{table_name}" ALTER COLUMN "{target_pk_col}" SET NOT NULL'))
    bind.execute(
        sa.text(
            f'ALTER TABLE public."{table_name}" ADD CONSTRAINT "{table_name}_pkey" PRIMARY KEY ("{target_pk_col}")'
        )
    )
    if target_pk_col == "serial_no" and saved_fks:
        bind.execute(
            sa.text(
                f'ALTER TABLE public."{table_name}" ADD CONSTRAINT "{table_name}_{require_source_col}_key" UNIQUE ("{require_source_col}")'
            )
        )

    for src_table, fk_name, fk_def in saved_fks:
        bind.execute(sa.text(f'ALTER TABLE public."{src_table}" ADD CONSTRAINT "{fk_name}" {fk_def}'))


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    for table_name, id_col in _TABLE_PRIMARY_KEYS:
        _swap_pk(bind, table_name, id_col, require_source_col="serial_no")


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    for table_name, id_col in _TABLE_PRIMARY_KEYS:
        _swap_pk(bind, table_name, "serial_no", require_source_col=id_col)
