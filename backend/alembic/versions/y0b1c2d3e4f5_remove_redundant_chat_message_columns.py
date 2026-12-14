"""Remove redundant chat message timestamp, status, and legacy ID columns."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "y0b1c2d3e4f5"
down_revision: Union[str, None] = "x9a1b2c3d4e5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    columns = {column["name"] for column in sa.inspect(bind).get_columns("chat_messages", schema="public")}
    if "started_at" in columns and "created_at" in columns:
        bind.execute(sa.text("UPDATE public.chat_messages SET started_at = created_at WHERE started_at IS NULL"))
    for name in ("created_at", "status", "error_code", "message_id"):
        if name in columns:
            op.drop_column("chat_messages", name, schema="public")


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    columns = {column["name"] for column in sa.inspect(bind).get_columns("chat_messages", schema="public")}
    if "created_at" not in columns:
        op.add_column("chat_messages", sa.Column("created_at", sa.DateTime(timezone=True), nullable=True), schema="public")
        bind.execute(sa.text("UPDATE public.chat_messages SET created_at = started_at"))
    if "status" not in columns:
        op.add_column("chat_messages", sa.Column("status", sa.String(50), nullable=True), schema="public")
        bind.execute(sa.text("UPDATE public.chat_messages SET status = CASE WHEN route = 'blocked' THEN 'blocked' WHEN error IS NOT NULL THEN 'failed' ELSE 'completed' END"))
    if "error_code" not in columns:
        op.add_column("chat_messages", sa.Column("error_code", sa.String(100), nullable=True), schema="public")
    if "message_id" not in columns:
        bind.execute(sa.text("ALTER TABLE public.chat_messages ADD COLUMN message_id UUID GENERATED ALWAYS AS (chat_message_id) STORED"))
