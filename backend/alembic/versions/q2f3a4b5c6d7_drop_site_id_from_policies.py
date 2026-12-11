"""Drop site ownership from policies; policies belong to companies."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "q2f3a4b5c6d7"
down_revision: Union[str, None] = "p1e2f3a4b5c6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    schema = "public" if bind.dialect.name == "postgresql" else None
    if "policies" not in inspector.get_table_names(schema=schema):
        return
    columns = {column["name"] for column in inspector.get_columns("policies", schema=schema)}
    if "site_id" not in columns:
        return

    if bind.dialect.name == "postgresql":
        for fk in inspector.get_foreign_keys("policies", schema="public"):
            if "site_id" in (fk.get("constrained_columns") or []):
                op.drop_constraint(fk["name"], "policies", schema="public", type_="foreignkey")
        for index in inspector.get_indexes("policies", schema="public"):
            if "site_id" in (index.get("column_names") or []):
                op.drop_index(index["name"], table_name="policies", schema="public")
        op.drop_column("policies", "site_id", schema="public")
    else:
        with op.batch_alter_table("policies", recreate="always") as batch_op:
            batch_op.drop_column("site_id")


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    schema = "public" if bind.dialect.name == "postgresql" else None
    if "policies" not in inspector.get_table_names(schema=schema):
        return
    columns = {column["name"] for column in inspector.get_columns("policies", schema=schema)}
    if "site_id" in columns:
        return

    if bind.dialect.name == "postgresql":
        op.add_column(
            "policies",
            sa.Column("site_id", sa.Uuid(as_uuid=True), nullable=True),
            schema="public",
        )
        op.create_foreign_key(
            "policies_site_id_fkey", "policies", "sites",
            ["site_id"], ["site_id"], ondelete="SET NULL",
            source_schema="public", referent_schema="public",
        )
        op.create_index("ix_policies_site_id", "policies", ["site_id"], schema="public")
    else:
        with op.batch_alter_table("policies", recreate="always") as batch_op:
            batch_op.add_column(sa.Column("site_id", sa.Uuid(as_uuid=True), nullable=True))
