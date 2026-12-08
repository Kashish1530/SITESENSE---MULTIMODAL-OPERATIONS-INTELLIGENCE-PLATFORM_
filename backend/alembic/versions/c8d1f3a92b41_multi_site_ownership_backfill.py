"""Add explicit site_id ownership to detections, findings, reports, reviews, and media with lossless backfill (M1.7)."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c8d1f3a92b41"
down_revision: Union[str, None] = "b7c9e2a41d63"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OWNED_TABLES = ("media", "detections", "findings", "reports", "reviews")


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())
    is_pg = "postgres" in bind.dialect.name.lower()

    site_pk_col = "site_id"
    if "sites" in existing_tables:
        site_cols = {c["name"] for c in inspector.get_columns("sites")}
        if "site_id" not in site_cols and "id" in site_cols:
            site_pk_col = "id"

    for table_name in OWNED_TABLES:
        if table_name not in existing_tables:
            continue
        cols = {c["name"] for c in inspector.get_columns(table_name)}
        if "site_id" not in cols:
            op.add_column(
                table_name,
                sa.Column("site_id", sa.Uuid(), nullable=True),
            )
            if "sites" in existing_tables:
                op.create_foreign_key(
                    f"fk_{table_name}_site_id_sites",
                    table_name,
                    "sites",
                    ["site_id"],
                    [site_pk_col],
                    ondelete="CASCADE",
                )
            op.create_index(
                f"ix_{table_name}_site_id",
                table_name,
                ["site_id"],
                unique=False,
            )

    from app.services.migration_service import MultiSiteMigrationService

    MultiSiteMigrationService.backfill_site_ids_in_connection(
        bind, existing_tables=existing_tables, is_pg=is_pg
    )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    for table_name in ("reviews", "reports", "findings", "detections"):
        if table_name not in existing_tables:
            continue
        cols = {c["name"] for c in inspector.get_columns(table_name)}
        if "site_id" in cols:
            indexes = {idx["name"] for idx in inspector.get_indexes(table_name)}
            if f"ix_{table_name}_site_id" in indexes:
                op.drop_index(f"ix_{table_name}_site_id", table_name=table_name)
            fks = {fk["name"] for fk in inspector.get_foreign_keys(table_name)}
            if f"fk_{table_name}_site_id_sites" in fks:
                op.drop_constraint(
                    f"fk_{table_name}_site_id_sites",
                    table_name,
                    type_="foreignkey",
                )
            op.drop_column(table_name, "site_id")
