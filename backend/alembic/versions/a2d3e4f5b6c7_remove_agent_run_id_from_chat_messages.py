"""Use chat_message_id as the audit identifier instead of agent_run_id."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a2d3e4f5b6c7"
down_revision: Union[str, None] = "z1c2d3e4f5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    columns = {column["name"] for column in sa.inspect(bind).get_columns("chat_messages", schema="public")}
    if "agent_run_id" not in columns:
        return
    # Keep existing distributed traces attached to each chat turn.
    if sa.inspect(bind).has_table("request_traces", schema="public"):
        trace_columns = {column["name"] for column in sa.inspect(bind).get_columns("request_traces", schema="public")}
        if "agent_run_id" in trace_columns:
            bind.execute(sa.text("""
                UPDATE public.request_traces AS traces
                SET agent_run_id = messages.chat_message_id
                FROM public.chat_messages AS messages
                WHERE traces.agent_run_id = messages.agent_run_id
            """))
    bind.execute(sa.text("DROP INDEX IF EXISTS public.ix_chat_messages_agent_run_id"))
    op.drop_column("chat_messages", "agent_run_id", schema="public")


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    columns = {column["name"] for column in sa.inspect(bind).get_columns("chat_messages", schema="public")}
    if "agent_run_id" not in columns:
        op.add_column("chat_messages", sa.Column("agent_run_id", sa.Uuid(), nullable=True), schema="public")
        bind.execute(sa.text("UPDATE public.chat_messages SET agent_run_id = chat_message_id"))
        bind.execute(sa.text("""
            CREATE UNIQUE INDEX IF NOT EXISTS ix_chat_messages_agent_run_id
            ON public.chat_messages (agent_run_id) WHERE agent_run_id IS NOT NULL
        """))
