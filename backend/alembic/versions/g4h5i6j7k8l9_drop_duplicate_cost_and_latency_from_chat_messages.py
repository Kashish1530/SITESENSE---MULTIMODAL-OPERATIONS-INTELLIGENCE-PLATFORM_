"""Drop duplicate estimated_cost_usd and agent_run_latency_ms columns from chat_messages."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "g4h5i6j7k8l9"
down_revision: Union[str, None] = "f3a4b5c6d7e8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    is_pg = bind.dialect.name == "postgresql"
    schema = "public" if is_pg else None
    cols = {c["name"] for c in inspector.get_columns("chat_messages", schema=schema)}
    table_ref = "public.chat_messages" if is_pg else "chat_messages"

    if "estimated_cost_usd" in cols and "cost_usd" in cols:
        bind.execute(
            sa.text(
                f"UPDATE {table_ref} SET cost_usd = COALESCE(cost_usd, estimated_cost_usd) "
                "WHERE cost_usd IS NULL AND estimated_cost_usd IS NOT NULL"
            )
        )
    if "agent_run_latency_ms" in cols and "total_latency_ms" in cols:
        bind.execute(
            sa.text(
                f"UPDATE {table_ref} SET total_latency_ms = COALESCE(total_latency_ms, agent_run_latency_ms) "
                "WHERE total_latency_ms IS NULL AND agent_run_latency_ms IS NOT NULL"
            )
        )

    for col in ("estimated_cost_usd", "agent_run_latency_ms"):
        if col in cols:
            op.drop_column("chat_messages", col, schema=schema)


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    is_pg = bind.dialect.name == "postgresql"
    schema = "public" if is_pg else None
    cols = {c["name"] for c in inspector.get_columns("chat_messages", schema=schema)}

    if "estimated_cost_usd" not in cols:
        op.add_column("chat_messages", sa.Column("estimated_cost_usd", sa.Float(), nullable=True), schema=schema)
    if "agent_run_latency_ms" not in cols:
        op.add_column("chat_messages", sa.Column("agent_run_latency_ms", sa.Float(), nullable=True), schema=schema)
