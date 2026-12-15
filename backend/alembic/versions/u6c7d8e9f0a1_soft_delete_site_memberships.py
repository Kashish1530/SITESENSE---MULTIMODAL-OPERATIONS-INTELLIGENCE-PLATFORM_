"""Preserve removed site assignments as inactive memberships."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "u6c7d8e9f0a1"
down_revision: Union[str, None] = "t5b6c7d8e9f0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("site_memberships", schema="public"):
        return
    columns = {
        column["name"]
        for column in inspector.get_columns("site_memberships", schema="public")
    }
    if "is_active" not in columns:
        op.add_column(
            "site_memberships",
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            schema="public",
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("site_memberships", schema="public"):
        return
    columns = {
        column["name"]
        for column in inspector.get_columns("site_memberships", schema="public")
    }
    if "is_active" in columns:
        op.drop_column("site_memberships", "is_active", schema="public")
