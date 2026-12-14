"""Drop obsolete agent_tool_calls and agent_runs tables superseded by chat_messages."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "i0d1e2f3a4b5"
down_revision: Union[str, None] = "h9c0d1e2f3a4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    is_pg = bind.dialect.name == "postgresql"
    schema = "public" if is_pg else None
    views = set(inspector.get_view_names(schema=schema))
    tables = set(inspector.get_table_names(schema=schema))

    for name in ("agent_tool_calls", "agent_runs"):
        if name in views:
            if is_pg:
                op.execute(sa.text(f"DROP VIEW IF EXISTS public.{name} CASCADE"))
            else:
                op.execute(sa.text(f"DROP VIEW IF EXISTS {name}"))
        elif name in tables:
            if is_pg:
                op.execute(sa.text(f"DROP TABLE IF EXISTS public.{name} CASCADE"))
            else:
                op.drop_table(name)


def downgrade() -> None:
    # Superseded permanently by chat_messages tool/audit columns (since v7d8e9f0a1b2).
    pass
