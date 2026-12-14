"""Drop unused users.user_context_archive and ensure is_active on chat_messages."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB


revision: str = "b3c4d5e6f7a8"
down_revision: Union[str, Sequence[str], None] = ("a2d3e4f5b6c7", "d4f1a2b3c456")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names(schema="public"))

    if "users" in tables:
        user_cols = {c["name"] for c in inspector.get_columns("users", schema="public")}
        if "user_context_archive" in user_cols:
            op.drop_column("users", "user_context_archive", schema="public")
        if "is_active" in user_cols:
            bind.execute(sa.text("UPDATE public.users SET is_active = true WHERE is_active IS NULL"))

    if "chat_messages" in tables:
        msg_cols = {c["name"] for c in inspector.get_columns("chat_messages", schema="public")}
        if "is_active" not in msg_cols:
            op.add_column(
                "chat_messages",
                sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
                schema="public",
            )
        bind.execute(sa.text("UPDATE public.chat_messages SET is_active = true WHERE is_active IS NULL"))


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names(schema="public"))

    if "chat_messages" in tables:
        msg_cols = {c["name"] for c in inspector.get_columns("chat_messages", schema="public")}
        if "is_active" in msg_cols:
            op.drop_column("chat_messages", "is_active", schema="public")

    if "users" in tables:
        user_cols = {c["name"] for c in inspector.get_columns("users", schema="public")}
        if "user_context_archive" not in user_cols:
            op.add_column(
                "users",
                sa.Column("user_context_archive", JSONB(), nullable=True),
                schema="public",
            )
