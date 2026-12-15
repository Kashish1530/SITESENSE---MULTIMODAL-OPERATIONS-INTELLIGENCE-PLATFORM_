"""Backfill inspections.job_id from latest jobs row and inspections.pass_rate from findings."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "s0t1u2v3w4x5"
down_revision: Union[str, None] = "r9s0t1u2v3w4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    is_pg = bind.dialect.name == "postgresql"
    schema = "public" if is_pg else None

    tables = set(inspector.get_table_names(schema=schema))
    if "inspections" not in tables or "jobs" not in tables or "findings" not in tables:
        return

    if is_pg:
        op.execute(
            sa.text("""
                UPDATE public.inspections i
                SET job_id = latest.job_id_str
                FROM (
                    SELECT DISTINCT ON (j.inspection_id)
                        j.inspection_id,
                        j.job_id::text AS job_id_str
                    FROM public.jobs j
                    WHERE j.inspection_id IS NOT NULL
                    ORDER BY j.inspection_id,
                             COALESCE(j.completed_at, j.started_at, j.created_at) DESC,
                             j.created_at DESC
                ) AS latest
                WHERE i.inspection_id = latest.inspection_id
                  AND (i.job_id IS NULL OR BTRIM(i.job_id) = '')
            """)
        )
        op.execute(
            sa.text("""
                UPDATE public.inspections i
                SET pass_rate = stats.computed_rate
                FROM (
                    SELECT f.inspection_id,
                           ROUND(
                               (
                                   (COUNT(*) - COUNT(*) FILTER (WHERE LOWER(COALESCE(f.status, '')) = 'fail'))::numeric
                                   / NULLIF(COUNT(*), 0)::numeric
                               ) * 100.0,
                               1
                           )::double precision AS computed_rate
                    FROM public.findings f
                    GROUP BY f.inspection_id
                ) AS stats
                WHERE i.inspection_id = stats.inspection_id
                  AND i.pass_rate IS NULL
            """)
        )
        op.execute(
            sa.text("""
                UPDATE public.inspections i
                SET pass_rate = 100.0
                WHERE i.pass_rate IS NULL
                  AND LOWER(COALESCE(i.status, '')) = 'completed'
                  AND NOT EXISTS (
                      SELECT 1 FROM public.findings f WHERE f.inspection_id = i.inspection_id
                  )
                  AND NOT EXISTS (
                      SELECT 1 FROM public.jobs j WHERE j.inspection_id = i.inspection_id AND j.status = 'failed'
                  )
            """)
        )


def downgrade() -> None:
    pass
