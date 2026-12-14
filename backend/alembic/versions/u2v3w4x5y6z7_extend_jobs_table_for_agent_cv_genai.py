"""Extend jobs table with site_id and user_id for CV, Report, Policy, and Agent/GenAI jobs."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "u2v3w4x5y6z7"
down_revision: Union[str, None] = "t1u2v3w4x5y6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    is_pg = bind.dialect.name == "postgresql"
    schema = "public" if is_pg else None

    tables = set(inspector.get_table_names(schema=schema))
    if "jobs" not in tables:
        return

    job_cols = {c["name"] for c in inspector.get_columns("jobs", schema=schema)}
    if "site_id" not in job_cols:
        op.add_column("jobs", sa.Column("site_id", sa.Uuid(as_uuid=True), nullable=True))
    if "user_id" not in job_cols:
        op.add_column("jobs", sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=True))

    if is_pg:
        op.execute(
            sa.text(
                """
                DO $$
                BEGIN
                    IF NOT EXISTS (
                        SELECT 1 FROM pg_constraint WHERE conname = 'fk_jobs_site_id_sites'
                    ) THEN
                        ALTER TABLE public.jobs
                        ADD CONSTRAINT fk_jobs_site_id_sites
                        FOREIGN KEY (site_id) REFERENCES public.sites(site_id) ON DELETE CASCADE;
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM pg_constraint WHERE conname = 'fk_jobs_user_id_users'
                    ) THEN
                        ALTER TABLE public.jobs
                        ADD CONSTRAINT fk_jobs_user_id_users
                        FOREIGN KEY (user_id) REFERENCES public.users(user_id) ON DELETE SET NULL;
                    END IF;
                END
                $$;
                """
            )
        )
        op.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_jobs_site_id ON public.jobs (site_id)"))
        op.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_jobs_user_id ON public.jobs (user_id)"))

        # Backfill site_id and user_id from linked inspection records when missing
        if "inspections" in tables:
            op.execute(
                sa.text(
                    """
                    UPDATE public.jobs AS j
                    SET
                        site_id = COALESCE(j.site_id, i.site_id),
                        user_id = COALESCE(j.user_id, i.user_id)
                    FROM public.inspections AS i
                    WHERE j.inspection_id = i.inspection_id
                      AND (j.site_id IS NULL OR j.user_id IS NULL)
                    """
                )
            )
    else:
        existing_indexes = {idx.get("name") for idx in inspector.get_indexes("jobs")}
        if "ix_jobs_site_id" not in existing_indexes:
            op.create_index("ix_jobs_site_id", "jobs", ["site_id"])
        if "ix_jobs_user_id" not in existing_indexes:
            op.create_index("ix_jobs_user_id", "jobs", ["user_id"])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    is_pg = bind.dialect.name == "postgresql"
    schema = "public" if is_pg else None

    tables = set(inspector.get_table_names(schema=schema))
    if "jobs" not in tables:
        return

    if is_pg:
        op.execute(sa.text("ALTER TABLE public.jobs DROP CONSTRAINT IF EXISTS fk_jobs_site_id_sites"))
        op.execute(sa.text("ALTER TABLE public.jobs DROP CONSTRAINT IF EXISTS fk_jobs_user_id_users"))
        op.execute(sa.text("DROP INDEX IF EXISTS public.ix_jobs_site_id"))
        op.execute(sa.text("DROP INDEX IF EXISTS public.ix_jobs_user_id"))
        op.execute(sa.text("ALTER TABLE public.jobs DROP COLUMN IF EXISTS user_id"))
        op.execute(sa.text("ALTER TABLE public.jobs DROP COLUMN IF EXISTS site_id"))
    else:
        job_cols = {c["name"] for c in inspector.get_columns("jobs")}
        with op.batch_alter_table("jobs") as batch_op:
            if "user_id" in job_cols:
                batch_op.drop_column("user_id")
            if "site_id" in job_cols:
                batch_op.drop_column("site_id")
