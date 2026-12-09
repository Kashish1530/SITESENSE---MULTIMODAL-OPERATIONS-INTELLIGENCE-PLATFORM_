"""Add companies hierarchy table and sites.company_id multi-site ownership."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d9e2a4b81c52"
down_revision: Union[str, None] = "c8d1f3a92b41"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "companies" not in existing_tables:
        op.create_table(
            "companies",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("name", sa.String(length=255), nullable=False),
            sa.Column("code", sa.String(length=50), nullable=False),
            sa.Column("industry", sa.String(length=100), nullable=False, server_default="industrial"),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default="true"),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_companies_name", "companies", ["name"], unique=True)
        op.create_index("ix_companies_code", "companies", ["code"], unique=True)

    if "sites" in existing_tables:
        cols = {c["name"] for c in inspector.get_columns("sites")}
        if "company_id" not in cols:
            op.add_column("sites", sa.Column("company_id", sa.Uuid(), nullable=True))
            op.create_foreign_key(
                "fk_sites_company_id_companies",
                "sites",
                "companies",
                ["company_id"],
                ["id"],
                ondelete="SET NULL",
            )
            op.create_index("ix_sites_company_id", "sites", ["company_id"], unique=False)


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "sites" in existing_tables:
        cols = {c["name"] for c in inspector.get_columns("sites")}
        if "company_id" in cols:
            indexes = {idx["name"] for idx in inspector.get_indexes("sites")}
            if "ix_sites_company_id" in indexes:
                op.drop_index("ix_sites_company_id", table_name="sites")
            fks = {fk["name"] for fk in inspector.get_foreign_keys("sites")}
            if "fk_sites_company_id_companies" in fks:
                op.drop_constraint("fk_sites_company_id_companies", "sites", type_="foreignkey")
            op.drop_column("sites", "company_id")

    if "companies" in existing_tables:
        op.drop_index("ix_companies_code", table_name="companies")
        op.drop_index("ix_companies_name", table_name="companies")
        op.drop_table("companies")
