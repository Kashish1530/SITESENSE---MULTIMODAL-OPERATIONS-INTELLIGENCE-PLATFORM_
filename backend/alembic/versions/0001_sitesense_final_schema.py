"""SiteSense final squashed baseline schema (35 tables, pgvector, triggers, and sequential serial_no)."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0001_final"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _q(ident: str) -> str:
    return '"' + ident.replace('"', '""') + '"'


def _build_order_expr(cols: set[str], pk_cols: list[str]) -> str:
    parts: list[str] = []
    for ts_col in ("created_at", "occurred_at", "started_at", "issued_at", "updated_at"):
        if ts_col in cols:
            parts.append(f"{_q(ts_col)} ASC NULLS LAST")
            break
    parts.append('"serial_no" ASC NULLS LAST')
    for pk_c in pk_cols:
        if pk_c != "serial_no":
            parts.append(f"{_q(pk_c)} ASC")
    return ", ".join(parts)


def upgrade() -> None:
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"

    from app.db.base import Base

    if is_pg:
        bind.execute(sa.text("CREATE EXTENSION IF NOT EXISTS pgcrypto"))
        bind.execute(sa.text("CREATE EXTENSION IF NOT EXISTS vector"))

    # Create all SQLAlchemy-managed ORM tables (32 tables)
    Base.metadata.create_all(bind=bind, checkfirst=True)

    if not is_pg:
        return

    with op.get_context().autocommit_block():
        bind.execute(sa.text("SET lock_timeout = '15s'"))

        # Non-ORM transient RAG document tables
        bind.execute(
            sa.text(
                """
                CREATE TABLE IF NOT EXISTS public.document (
                    doc_id VARCHAR(100) PRIMARY KEY,
                    title VARCHAR(255) NOT NULL,
                    source_file VARCHAR(512) NOT NULL,
                    file_path VARCHAR(512),
                    description TEXT,
                    effective_date DATE DEFAULT '2026-01-01'::date,
                    created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
                    deleted_at TIMESTAMPTZ,
                    site_id UUID REFERENCES public.sites(site_id) ON DELETE SET NULL,
                    is_active BOOLEAN NOT NULL DEFAULT true
                )
                """
            )
        )
        bind.execute(
            sa.text(
                """
                CREATE TABLE IF NOT EXISTS public.document_chunks (
                    doc_chunk_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                    doc_index INTEGER,
                    retrieval_score DOUBLE PRECISION DEFAULT 1.0,
                    content TEXT,
                    page_number INTEGER,
                    section_heading VARCHAR(255),
                    embeddings vector,
                    embedding_id VARCHAR(255),
                    created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
                    deleted_at TIMESTAMPTZ,
                    doc_id VARCHAR(100) REFERENCES public.document(doc_id) ON DELETE CASCADE,
                    is_active BOOLEAN NOT NULL DEFAULT true
                )
                """
            )
        )

        # Compatibility mirror columns synced by sync_cv_mirror_cols()
        bind.execute(
            sa.text("ALTER TABLE public.tracking_results ADD COLUMN IF NOT EXISTS tracking_results_id UUID")
        )
        bind.execute(
            sa.text("ALTER TABLE public.zone_configs ADD COLUMN IF NOT EXISTS zone_configs_id UUID")
        )
        bind.execute(
            sa.text("ALTER TABLE public.zone_configs ADD COLUMN IF NOT EXISTS geometry JSONB")
        )

        # Ensure every public base table has serial_no
        inspector = sa.inspect(bind)
        all_tables = [
            r[0]
            for r in bind.execute(
                sa.text(
                    """
                    SELECT table_name
                    FROM information_schema.tables
                    WHERE table_schema = 'public' AND table_type = 'BASE TABLE'
                    ORDER BY table_name
                    """
                )
            ).fetchall()
        ]
        for tbl in all_tables:
            cols = {c["name"] for c in inspector.get_columns(tbl, schema="public")}
            if "serial_no" not in cols:
                bind.execute(
                    sa.text(f"ALTER TABLE public.{_q(tbl)} ADD COLUMN IF NOT EXISTS serial_no INTEGER")
                )

        # Install CV mirror & sequential serial_no trigger functions
        bind.execute(
            sa.text(
                """
                CREATE OR REPLACE FUNCTION public.sync_cv_mirror_cols()
                RETURNS trigger
                LANGUAGE plpgsql
                AS $function$
                BEGIN
                    IF TG_TABLE_NAME = 'detections' THEN
                        NEW.detection_id := COALESCE(NEW.detection_id, gen_random_uuid());
                        NEW.frame_no := COALESCE(NEW.frame_no, 0);
                        NEW.track_id := COALESCE(NEW.track_id, 0);
                        NEW.timestamp_seconds := COALESCE(
                            NEW.timestamp_seconds,
                            ROUND((COALESCE(NEW.frame_no, 0)::numeric / 30.0), 2)::double precision
                        );
                    ELSIF TG_TABLE_NAME = 'tracking_results' THEN
                        NEW.tracking_results_id := COALESCE(NEW.tracking_results_id, NEW.id);
                    ELSIF TG_TABLE_NAME = 'zone_configs' THEN
                        NEW.zone_configs_id := COALESCE(NEW.zone_configs_id, NEW.id);
                        NEW.geometry := COALESCE(NEW.geometry, NEW.coordinates::jsonb);
                    END IF;
                    RETURN NEW;
                END;
                $function$;
                """
            )
        )

        bind.execute(
            sa.text(
                """
                CREATE OR REPLACE FUNCTION public.assign_sequential_serial_no()
                RETURNS trigger
                LANGUAGE plpgsql
                AS $$
                DECLARE
                    v_max integer;
                    v_seq text;
                BEGIN
                    PERFORM pg_advisory_xact_lock(hashtext('serial_no:' || TG_TABLE_NAME));
                    EXECUTE format(
                        'SELECT COALESCE(MAX(serial_no), 0) FROM %I.%I',
                        TG_TABLE_SCHEMA,
                        TG_TABLE_NAME
                    ) INTO v_max;
                    IF NEW.serial_no IS NULL OR NEW.serial_no <> (v_max + 1) THEN
                        NEW.serial_no := v_max + 1;
                    END IF;
                    v_seq := pg_get_serial_sequence(
                        format('%I.%I', TG_TABLE_SCHEMA, TG_TABLE_NAME),
                        'serial_no'
                    );
                    IF v_seq IS NOT NULL THEN
                        PERFORM setval(v_seq, GREATEST(NEW.serial_no, 1), true);
                    END IF;
                    RETURN NEW;
                END;
                $$;
                """
            )
        )

        # Attach CV mirror triggers
        for cv_tbl, trg_name in (
            ("detections", "trg_detections_sync_cv"),
            ("tracking_results", "trg_tracking_results_sync_cv"),
            ("zone_configs", "trg_zone_configs_sync_cv"),
        ):
            bind.execute(sa.text(f"DROP TRIGGER IF EXISTS {trg_name} ON public.{cv_tbl}"))
            bind.execute(
                sa.text(
                    f"""
                    CREATE TRIGGER {trg_name}
                    BEFORE INSERT ON public.{cv_tbl}
                    FOR EACH ROW
                    EXECUTE FUNCTION public.sync_cv_mirror_cols()
                    """
                )
            )

        # Enforce contiguous 1..N serial_no, synced sequences, indexes, and triggers across all 35 tables
        inspector = sa.inspect(bind)
        for tbl in all_tables:
            tbl_ref = f"public.{_q(tbl)}"
            cols = {c["name"] for c in inspector.get_columns(tbl, schema="public")}
            pk_info = inspector.get_pk_constraint(tbl, schema="public") or {}
            pk_cols = list(pk_info.get("constrained_columns") or [])
            order_expr = _build_order_expr(cols, pk_cols)

            stats = bind.execute(
                sa.text(
                    f"""
                    SELECT
                        COUNT(*),
                        MIN(serial_no),
                        MAX(serial_no),
                        COUNT(DISTINCT serial_no),
                        COUNT(*) FILTER (WHERE serial_no IS NULL)
                    FROM {tbl_ref}
                    """
                )
            ).fetchone()
            row_cnt = int(stats[0] or 0)
            mn, mx = stats[1], stats[2]
            dist_cnt, null_cnt = int(stats[3] or 0), int(stats[4] or 0)

            needs_renumber = False
            if row_cnt > 0:
                if null_cnt > 0 or mn != 1 or mx != row_cnt or dist_cnt != row_cnt:
                    needs_renumber = True
                else:
                    out_of_order = bind.execute(
                        sa.text(
                            f"""
                            WITH expected AS (
                                SELECT ctid, ROW_NUMBER() OVER (ORDER BY {order_expr})::integer AS target_sn, serial_no
                                FROM {tbl_ref}
                            )
                            SELECT 1 FROM expected WHERE serial_no IS DISTINCT FROM target_sn LIMIT 1
                            """
                        )
                    ).first()
                    if out_of_order is not None:
                        needs_renumber = True

            if needs_renumber and row_cnt > 0:
                bind.execute(
                    sa.text(
                        f"""
                        WITH ordered AS (
                            SELECT ctid, ROW_NUMBER() OVER (ORDER BY {order_expr})::integer AS new_sn
                            FROM {tbl_ref}
                        )
                        UPDATE {tbl_ref} AS t
                        SET serial_no = ordered.new_sn
                        FROM ordered
                        WHERE t.ctid = ordered.ctid
                          AND t.serial_no IS DISTINCT FROM ordered.new_sn
                        """
                    )
                )

            seq_name = bind.execute(
                sa.text("SELECT pg_get_serial_sequence(:tbl_ref, 'serial_no')"),
                {"tbl_ref": tbl_ref},
            ).scalar()
            if not seq_name:
                seq_ident = f"{tbl}_serial_no_seq"
                seq_ref = f"public.{_q(seq_ident)}"
                bind.execute(sa.text(f"CREATE SEQUENCE IF NOT EXISTS {seq_ref} INCREMENT BY 1 CACHE 1"))
                bind.execute(sa.text(f"ALTER SEQUENCE {seq_ref} OWNED BY {tbl_ref}.serial_no"))
                seq_name = seq_ref

            bind.execute(sa.text(f"ALTER SEQUENCE {seq_name} INCREMENT BY 1 CACHE 1"))
            col_meta = bind.execute(
                sa.text(
                    """
                    SELECT is_nullable, column_default
                    FROM information_schema.columns
                    WHERE table_schema = 'public' AND table_name = :tbl AND column_name = 'serial_no'
                    """
                ),
                {"tbl": tbl},
            ).fetchone()
            if col_meta and col_meta[0] == "YES":
                bind.execute(sa.text(f"ALTER TABLE {tbl_ref} ALTER COLUMN serial_no SET NOT NULL"))
            expected_def = f"nextval('{seq_name}'::regclass)"
            if not col_meta or not col_meta[1]:
                bind.execute(
                    sa.text(f"ALTER TABLE {tbl_ref} ALTER COLUMN serial_no SET DEFAULT {expected_def}")
                )

            bind.execute(
                sa.text("SELECT setval(:seq, :val, :is_called)"),
                {"seq": seq_name, "val": max(1, row_cnt), "is_called": row_cnt > 0},
            )

            idx_name = f"ix_{tbl}_serial_no"
            bind.execute(
                sa.text(f"CREATE INDEX IF NOT EXISTS {_q(idx_name)} ON {tbl_ref} (serial_no)")
            )
            bind.execute(sa.text(f"DROP TRIGGER IF EXISTS trg_00_assign_serial_no ON {tbl_ref}"))
            bind.execute(
                sa.text(
                    f"""
                    CREATE TRIGGER trg_00_assign_serial_no
                    BEFORE INSERT ON {tbl_ref}
                    FOR EACH ROW
                    EXECUTE FUNCTION public.assign_sequential_serial_no()
                    """
                )
            )
            if row_cnt > 0 and needs_renumber:
                bind.execute(sa.text(f"CLUSTER {tbl_ref} USING {_q(idx_name)}"))

        bind.execute(sa.text("RESET lock_timeout"))


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    with op.get_context().autocommit_block():
        bind.execute(sa.text("DROP FUNCTION IF EXISTS public.assign_sequential_serial_no() CASCADE"))
        bind.execute(sa.text("DROP FUNCTION IF EXISTS public.sync_cv_mirror_cols() CASCADE"))
