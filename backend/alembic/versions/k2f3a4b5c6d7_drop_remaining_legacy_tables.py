"""Drop all superseded legacy tables (agent_tool_calls, agent_runs, user_memory, site_memory, site_memberships)."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "k2f3a4b5c6d7"
down_revision: Union[str, None] = "j1e2f3a4b5c6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_LEGACY_TARGETS = (
    "agent_tool_calls",
    "agent_runs",
    "user_memory",
    "site_memory",
    "site_memberships",
)


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    is_pg = bind.dialect.name == "postgresql"
    schema = "public" if is_pg else None
    views = set(inspector.get_view_names(schema=schema))
    tables = set(inspector.get_table_names(schema=schema))

    for name in _LEGACY_TARGETS:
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
    pass
