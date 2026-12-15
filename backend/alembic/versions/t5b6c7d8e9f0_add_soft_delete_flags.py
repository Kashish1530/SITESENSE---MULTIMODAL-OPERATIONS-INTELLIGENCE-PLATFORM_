"""Add soft-delete flags to frontend-deletable records."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "t5b6c7d8e9f0"
down_revision: Union[str, None] = "s4a5b6c7d8e9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    for table in ("companies", "inspections", "media", "chat_sessions", "document", "document_chunks"):
        if table not in inspector.get_table_names():
            continue
        columns = {column["name"] for column in inspector.get_columns(table)}
        if "is_active" not in columns:
            op.add_column(
                table,
                sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    for table in ("document_chunks", "document", "chat_sessions", "media", "inspections", "companies"):
        if table not in inspector.get_table_names():
            continue
        columns = {column["name"] for column in inspector.get_columns(table)}
        if "is_active" in columns:
            op.drop_column(table, "is_active")
