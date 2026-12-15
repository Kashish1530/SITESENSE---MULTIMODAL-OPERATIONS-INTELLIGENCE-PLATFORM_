"""Add session_id and site_id FKs to chat_analysis and enforce sequential 1..N serial_no ordering."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "j7k8l9m0n1o2"
down_revision: Union[str, None] = "i6j7k8l9m0n1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    is_pg = bind.dialect.name == "postgresql"
    schema = "public" if is_pg else None
    tables = set(inspector.get_table_names(schema=schema))

    # 1. Add scalar session_id & site_id FK columns to chat_analysis for Neon DB expandability
    if "chat_analysis" in tables:
        ca_cols = {c["name"] for c in inspector.get_columns("chat_analysis", schema=schema)}
        if "session_id" not in ca_cols:
            op.add_column("chat_analysis", sa.Column("session_id", sa.Uuid(as_uuid=True), nullable=True))
        if "site_id" not in ca_cols:
            op.add_column("chat_analysis", sa.Column("site_id", sa.Uuid(as_uuid=True), nullable=True))

        if is_pg:
            op.execute(
                sa.text(
                    """
                    DO $$
                    BEGIN
                        IF NOT EXISTS (
                            SELECT 1 FROM pg_constraint WHERE conname = 'fk_chat_analysis_session_id_chat_sessions'
                        ) THEN
                            ALTER TABLE public.chat_analysis
                            ADD CONSTRAINT fk_chat_analysis_session_id_chat_sessions
                            FOREIGN KEY (session_id) REFERENCES public.chat_sessions(session_id) ON DELETE SET NULL;
                        END IF;
                        IF NOT EXISTS (
                            SELECT 1 FROM pg_constraint WHERE conname = 'fk_chat_analysis_site_id_sites'
                        ) THEN
                            ALTER TABLE public.chat_analysis
                            ADD CONSTRAINT fk_chat_analysis_site_id_sites
                            FOREIGN KEY (site_id) REFERENCES public.sites(site_id) ON DELETE SET NULL;
                        END IF;
                    END
                    $$;
                    """
                )
            )
            op.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_chat_analysis_session_id ON public.chat_analysis (session_id)"))
            op.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_chat_analysis_site_id ON public.chat_analysis (site_id)"))

            # Backfill chat_analysis.session_id from latest valid session in session_ids JSONB
            op.execute(
                sa.text(
                    """
                    UPDATE public.chat_analysis AS ca
                    SET session_id = (
                        SELECT cs.session_id
                        FROM jsonb_array_elements_text(COALESCE(ca.session_ids, '[]'::jsonb)) WITH ORDINALITY AS elem(val, ord)
                        JOIN public.chat_sessions AS cs ON cs.session_id::text = elem.val
                        ORDER BY elem.ord DESC
                        LIMIT 1
                    )
                    WHERE ca.session_id IS NULL
                      AND jsonb_typeof(ca.session_ids) = 'array'
                    """
                )
            )

            # Backfill chat_analysis.site_id from first valid site in site_ids JSONB, linked session, or user
            op.execute(
                sa.text(
                    """
                    UPDATE public.chat_analysis AS ca
                    SET site_id = COALESCE(
                        (
                            SELECT s.site_id
                            FROM jsonb_array_elements_text(COALESCE(ca.site_ids, '[]'::jsonb)) WITH ORDINALITY AS elem(val, ord)
                            JOIN public.sites AS s ON s.site_id::text = elem.val
                            ORDER BY elem.ord ASC
                            LIMIT 1
                        ),
                        (SELECT cs.site_id FROM public.chat_sessions cs WHERE cs.session_id = ca.session_id),
                        (SELECT u.site_id FROM public.users u WHERE u.user_id = ca.user_id)
                    )
                    WHERE ca.site_id IS NULL
                    """
                )
            )
        else:
            existing_idx = {idx.get("name") for idx in inspector.get_indexes("chat_analysis")}
            if "ix_chat_analysis_session_id" not in existing_idx:
                op.create_index("ix_chat_analysis_session_id", "chat_analysis", ["session_id"])
            if "ix_chat_analysis_site_id" not in existing_idx:
                op.create_index("ix_chat_analysis_site_id", "chat_analysis", ["site_id"])

    # 2. Enforce contiguous 1..N sequential serial_no, align sequences, and CLUSTER heap storage in serial_no order
    if not is_pg:
        return

    sn_tables = [
        r[0]
        for r in bind.execute(
            sa.text(
                """
                SELECT table_name
                FROM information_schema.columns
                WHERE table_schema = 'public' AND column_name = 'serial_no'
                ORDER BY table_name
                """
            )
        ).fetchall()
    ]

    for tbl in sn_tables:
        cols = {c["name"] for c in inspector.get_columns(tbl, schema="public")}
        pk_info = inspector.get_pk_constraint(tbl, schema="public") or {}
        pk_cols = pk_info.get("constrained_columns") or []
        order_parts = []
        for ts_col in ("created_at", "started_at", "updated_at", "issued_at"):
            if ts_col in cols:
                order_parts.append(f'"{ts_col}" ASC NULLS LAST')
                break
        for pk_c in pk_cols:
            if pk_c != "serial_no":
                order_parts.append(f'"{pk_c}" ASC')
        order_parts.append('"serial_no" ASC NULLS LAST')
        order_expr = ", ".join(order_parts)

        stats = bind.execute(
            sa.text(
                f'SELECT COUNT(*), MIN(serial_no), MAX(serial_no), COUNT(*) FILTER (WHERE serial_no IS NULL) FROM public."{tbl}"'
            )
        ).fetchone()
        row_cnt, mn, mx, null_cnt = int(stats[0] or 0), stats[1], stats[2], int(stats[3] or 0)

        needs_renumber = False
        if row_cnt > 0:
            if null_cnt > 0 or mn != 1 or mx != row_cnt:
                needs_renumber = True
            elif tbl != "request_traces":
                # Verify existing order matches chronological order without gaps
                out_of_order = bind.execute(
                    sa.text(
                        f"""
                        WITH expected AS (
                            SELECT ctid, ROW_NUMBER() OVER (ORDER BY {order_expr}) AS target_sn, serial_no
                            FROM public."{tbl}"
                        )
                        SELECT 1 FROM expected WHERE serial_no IS DISTINCT FROM target_sn LIMIT 1
                        """
                    )
                ).first()
                if out_of_order is not None:
                    needs_renumber = True

        if needs_renumber and row_cnt > 0:
            # Safe two-step shift prevents unique/PK collisions during multi-row renumbering
            bind.execute(
                sa.text(
                    f'UPDATE public."{tbl}" SET serial_no = COALESCE(serial_no, 0) + 10000000'
                )
            )
            bind.execute(
                sa.text(
                    f"""
                    WITH ordered AS (
                        SELECT ctid, ROW_NUMBER() OVER (ORDER BY {order_expr}) AS new_sn
                        FROM public."{tbl}"
                    )
                    UPDATE public."{tbl}" AS t
                    SET serial_no = ordered.new_sn
                    FROM ordered
                    WHERE t.ctid = ordered.ctid
                    """
                )
            )

        seq_name = bind.execute(
            sa.text("SELECT pg_get_serial_sequence(:tbl_ref, 'serial_no')"),
            {"tbl_ref": f'public."{tbl}"'},
        ).scalar()
        if seq_name:
            bind.execute(
                sa.text("SELECT setval(:seq, :val, :is_called)"),
                {"seq": seq_name, "val": max(1, row_cnt), "is_called": row_cnt > 0},
            )

        # Ensure an index exists on serial_no and CLUSTER heap tuples in serial_no order
        idx_name = f"ix_{tbl}_serial_no"
        bind.execute(
            sa.text(f'CREATE INDEX IF NOT EXISTS "{idx_name}" ON public."{tbl}" (serial_no)')
        )
        if row_cnt > 0:
            bind.execute(
                sa.text(f'CLUSTER public."{tbl}" USING "{idx_name}"')
            )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    is_pg = bind.dialect.name == "postgresql"
    schema = "public" if is_pg else None
    tables = set(inspector.get_table_names(schema=schema))

    if "chat_analysis" in tables:
        if is_pg:
            op.execute(sa.text("ALTER TABLE public.chat_analysis DROP CONSTRAINT IF EXISTS fk_chat_analysis_site_id_sites"))
            op.execute(sa.text("ALTER TABLE public.chat_analysis DROP CONSTRAINT IF EXISTS fk_chat_analysis_session_id_chat_sessions"))
            op.execute(sa.text("DROP INDEX IF EXISTS public.ix_chat_analysis_site_id"))
            op.execute(sa.text("DROP INDEX IF EXISTS public.ix_chat_analysis_session_id"))
            op.execute(sa.text("ALTER TABLE public.chat_analysis DROP COLUMN IF EXISTS site_id"))
            op.execute(sa.text("ALTER TABLE public.chat_analysis DROP COLUMN IF EXISTS session_id"))
        else:
            ca_cols = {c["name"] for c in inspector.get_columns("chat_analysis")}
            with op.batch_alter_table("chat_analysis") as batch_op:
                if "site_id" in ca_cols:
                    batch_op.drop_column("site_id")
                if "session_id" in ca_cols:
                    batch_op.drop_column("session_id")
