"""Add company_id foreign key to policies table and backfill from sites."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "n9c0d1e2f3a4"
down_revision: Union[str, None] = "m8b9c0d1e2f3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())
    if "policies" not in existing_tables:
        return

    is_pg = "postgres" in bind.dialect.name.lower()
    pol_cols = {c["name"] for c in inspector.get_columns("policies")}

    if "company_id" not in pol_cols:
        if is_pg:
            bind.execute(
                sa.text(
                    "ALTER TABLE policies ADD COLUMN IF NOT EXISTS company_id UUID REFERENCES companies(company_id) ON DELETE SET NULL"
                )
            )
        else:
            with op.batch_alter_table("policies") as batch_op:
                batch_op.add_column(sa.Column("company_id", sa.Uuid(as_uuid=True), nullable=True))

    if is_pg:
        bind.execute(
            sa.text("CREATE INDEX IF NOT EXISTS ix_policies_company_id ON policies (company_id)")
        )
        if "sites" in existing_tables:
            bind.execute(
                sa.text(
                    """
                    UPDATE policies p
                    SET company_id = s.company_id
                    FROM sites s
                    WHERE p.site_id = s.site_id
                      AND p.company_id IS NULL
                      AND s.company_id IS NOT NULL
                    """
                )
            )
    else:
        pol_indexes = {idx["name"] for idx in inspector.get_indexes("policies")}
        if "ix_policies_company_id" not in pol_indexes:
            op.create_index("ix_policies_company_id", "policies", ["company_id"])
        if "sites" in existing_tables:
            bind.execute(
                sa.text(
                    """
                    UPDATE policies
                    SET company_id = (
                        SELECT s.company_id FROM sites s
                        WHERE s.site_id = policies.site_id
                    )
                    WHERE company_id IS NULL
                      AND site_id IS NOT NULL
                    """
                )
            )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())
    if "policies" not in existing_tables:
        return

    is_pg = "postgres" in bind.dialect.name.lower()
    pol_cols = {c["name"] for c in inspector.get_columns("policies")}
    if "company_id" in pol_cols:
        if is_pg:
            bind.execute(sa.text("DROP INDEX IF EXISTS ix_policies_company_id"))
            bind.execute(sa.text("ALTER TABLE policies DROP COLUMN IF EXISTS company_id"))
        else:
            with op.batch_alter_table("policies") as batch_op:
                batch_op.drop_column("company_id")
