"""Update chat_analysis for 5-session user_summary batches and add chat_messages.memory_type."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "g8b9c0d1e2f3"
down_revision: Union[str, None] = "f7a8b9c0d1e2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    msg_cols = {c["name"] for c in inspector.get_columns("chat_messages", schema="public")}
    if "memory_type" not in msg_cols:
        op.add_column(
            "chat_messages",
            sa.Column("memory_type", sa.String(length=50), nullable=True),
            schema="public",
        )
        op.execute(
            sa.text(
                """
                UPDATE public.chat_messages
                SET memory_type = 'short_term_memory'
                WHERE memory_used = true AND memory_type IS NULL
                """
            )
        )

    ca_cols = {c["name"] for c in inspector.get_columns("chat_analysis", schema="public")}
    if "summary" in ca_cols and "user_summary" not in ca_cols:
        op.alter_column(
            "chat_analysis",
            "summary",
            new_column_name="user_summary",
            existing_type=sa.Text(),
            existing_nullable=True,
            schema="public",
        )
        ca_cols.add("user_summary")
    elif "user_summary" not in ca_cols:
        op.add_column(
            "chat_analysis",
            sa.Column("user_summary", sa.Text(), nullable=True),
            schema="public",
        )

    # Clear legacy 1-row-per-session rows so batches cleanly start from 5-session user_summary groups
    op.execute(sa.text("DELETE FROM public.chat_analysis"))

    op.alter_column(
        "chat_analysis",
        "session_id",
        existing_type=sa.Uuid(),
        nullable=True,
        schema="public",
    )

    if "batch_index" not in ca_cols:
        op.add_column(
            "chat_analysis",
            sa.Column("batch_index", sa.Integer(), server_default="1", nullable=False),
            schema="public",
        )
    if "session_count" not in ca_cols:
        op.add_column(
            "chat_analysis",
            sa.Column("session_count", sa.Integer(), server_default="5", nullable=False),
            schema="public",
        )
    if "session_ids" not in ca_cols:
        op.add_column(
            "chat_analysis",
            sa.Column("session_ids", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
            schema="public",
        )

    existing_uqs = {
        uc["name"] for uc in inspector.get_unique_constraints("chat_analysis", schema="public")
    }
    if "uq_chat_analysis_user_batch" not in existing_uqs:
        op.create_unique_constraint(
            "uq_chat_analysis_user_batch",
            "chat_analysis",
            ["user_id", "batch_index"],
            schema="public",
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    existing_uqs = {
        uc["name"] for uc in inspector.get_unique_constraints("chat_analysis", schema="public")
    }
    if "uq_chat_analysis_user_batch" in existing_uqs:
        op.drop_constraint(
            "uq_chat_analysis_user_batch",
            "chat_analysis",
            schema="public",
            type_="unique",
        )

    ca_cols = {c["name"] for c in inspector.get_columns("chat_analysis", schema="public")}
    for col in ("session_ids", "session_count", "batch_index"):
        if col in ca_cols:
            op.drop_column("chat_analysis", col, schema="public")
    if "user_summary" in ca_cols and "summary" not in ca_cols:
        op.alter_column(
            "chat_analysis",
            "user_summary",
            new_column_name="summary",
            existing_type=sa.Text(),
            existing_nullable=True,
            schema="public",
        )

    msg_cols = {c["name"] for c in inspector.get_columns("chat_messages", schema="public")}
    if "memory_type" in msg_cols:
        op.drop_column("chat_messages", "memory_type", schema="public")
