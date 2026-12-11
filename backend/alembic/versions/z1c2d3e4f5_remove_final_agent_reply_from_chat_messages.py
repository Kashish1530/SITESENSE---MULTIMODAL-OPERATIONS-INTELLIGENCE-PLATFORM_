"""Remove the duplicate final_agent_reply chat column."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "z1c2d3e4f5"
down_revision: Union[str, None] = "y0b1c2d3e4f5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    columns = {column["name"] for column in sa.inspect(bind).get_columns("chat_messages", schema="public")}
    if "final_agent_reply" in columns:
        if "assistant_response" in columns:
            bind.execute(sa.text("UPDATE public.chat_messages SET assistant_response = final_agent_reply WHERE assistant_response IS NULL"))
        op.drop_column("chat_messages", "final_agent_reply", schema="public")


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    columns = {column["name"] for column in sa.inspect(bind).get_columns("chat_messages", schema="public")}
    if "final_agent_reply" not in columns:
        op.add_column("chat_messages", sa.Column("final_agent_reply", sa.Text(), nullable=True), schema="public")
        bind.execute(sa.text("UPDATE public.chat_messages SET final_agent_reply = assistant_response"))
