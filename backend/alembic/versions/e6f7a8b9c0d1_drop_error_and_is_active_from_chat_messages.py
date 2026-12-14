"""Drop error and is_active columns from chat_messages."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e6f7a8b9c0d1"
down_revision: Union[str, None] = "d5e6f7a8b9c0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    cols = {c["name"] for c in inspector.get_columns("chat_messages", schema="public")}
    if "error" in cols:
        op.drop_column("chat_messages", "error", schema="public")
    if "is_active" in cols:
        op.drop_column("chat_messages", "is_active", schema="public")


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    cols = {c["name"] for c in inspector.get_columns("chat_messages", schema="public")}
    if "is_active" not in cols:
        op.add_column(
            "chat_messages",
            sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False),
            schema="public",
        )
    if "error" not in cols:
        op.add_column(
            "chat_messages",
            sa.Column("error", sa.Text(), nullable=True),
            schema="public",
        )
