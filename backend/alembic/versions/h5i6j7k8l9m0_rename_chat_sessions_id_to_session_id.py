"""Rename chat_sessions.id primary key column to session_id."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "h5i6j7k8l9m0"
down_revision: Union[str, None] = "g4h5i6j7k8l9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    is_pg = bind.dialect.name == "postgresql"
    schema = "public" if is_pg else None
    cols = {c["name"] for c in inspector.get_columns("chat_sessions", schema=schema)}

    if "id" in cols and "session_id" not in cols:
        op.alter_column(
            "chat_sessions",
            "id",
            new_column_name="session_id",
            existing_type=sa.Uuid(),
            existing_nullable=False,
            schema=schema,
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    is_pg = bind.dialect.name == "postgresql"
    schema = "public" if is_pg else None
    cols = {c["name"] for c in inspector.get_columns("chat_sessions", schema=schema)}

    if "session_id" in cols and "id" not in cols:
        op.alter_column(
            "chat_sessions",
            "session_id",
            new_column_name="id",
            existing_type=sa.Uuid(),
            existing_nullable=False,
            schema=schema,
        )
