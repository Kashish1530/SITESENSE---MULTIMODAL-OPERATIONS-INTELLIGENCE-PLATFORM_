"""Name the chat message UUID chat_message_id."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "w8f0a1b2c3d4"
down_revision: Union[str, None] = "v7d8e9f0a1b2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    columns = {column["name"] for column in sa.inspect(bind).get_columns("chat_messages", schema="public")}
    if "message_id" in columns and "chat_message_id" not in columns:
        op.alter_column(
            "chat_messages",
            "message_id",
            new_column_name="chat_message_id",
            schema="public",
            existing_type=sa.Uuid(),
        )
        columns.remove("message_id")
        columns.add("chat_message_id")
    # Preserve compatibility for SQL clients that still select message_id.
    if "chat_message_id" in columns and "message_id" not in columns:
        bind.execute(sa.text("""
            ALTER TABLE public.chat_messages
            ADD COLUMN message_id UUID GENERATED ALWAYS AS (chat_message_id) STORED
        """))


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    columns = {column["name"] for column in sa.inspect(bind).get_columns("chat_messages", schema="public")}
    if "message_id" in columns:
        op.drop_column("chat_messages", "message_id", schema="public")
    if "chat_message_id" in columns:
        op.alter_column(
            "chat_messages",
            "chat_message_id",
            new_column_name="message_id",
            schema="public",
            existing_type=sa.Uuid(),
        )
