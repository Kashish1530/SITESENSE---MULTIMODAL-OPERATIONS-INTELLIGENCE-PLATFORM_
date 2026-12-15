"""Drop redundant session_id column from chat_analysis (superseded by session_ids)."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "w4x5y6z7a8b9"
down_revision: Union[str, None] = "v3w4x5y6z7a8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    schema = "public" if bind.dialect.name == "postgresql" else None
    cols = {c["name"] for c in inspector.get_columns("chat_analysis", schema=schema)}
    if "session_id" in cols:
        op.drop_column("chat_analysis", "session_id", schema=schema)


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    schema = "public" if bind.dialect.name == "postgresql" else None
    cols = {c["name"] for c in inspector.get_columns("chat_analysis", schema=schema)}
    if "session_id" not in cols:
        op.add_column(
            "chat_analysis",
            sa.Column("session_id", sa.Uuid(), nullable=True),
            schema=schema,
        )
        op.create_foreign_key(
            "chat_analysis_session_id_fkey",
            "chat_analysis",
            "chat_sessions",
            ["session_id"],
            ["id"],
            source_schema=schema,
            referent_schema=schema,
            ondelete="SET NULL",
        )
