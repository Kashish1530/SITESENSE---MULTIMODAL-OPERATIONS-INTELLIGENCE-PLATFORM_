"""Drop redundant tool_calls and argument columns from chat_messages (keep tool_name and result)."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "f3a4b5c6d7e8"
down_revision: Union[str, None] = "e2f3a4b5c6d7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    is_pg = bind.dialect.name == "postgresql"
    schema = "public" if is_pg else None
    cols = {c["name"] for c in inspector.get_columns("chat_messages", schema=schema)}

    for col in ("tool_calls", "argument"):
        if col in cols:
            op.drop_column("chat_messages", col, schema=schema)


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    is_pg = bind.dialect.name == "postgresql"
    schema = "public" if is_pg else None
    cols = {c["name"] for c in inspector.get_columns("chat_messages", schema=schema)}
    json_type = postgresql.JSONB(astext_type=sa.Text()) if is_pg else sa.JSON()

    if "argument" not in cols:
        op.add_column("chat_messages", sa.Column("argument", json_type, nullable=True), schema=schema)
    if "tool_calls" not in cols:
        op.add_column("chat_messages", sa.Column("tool_calls", json_type, nullable=True), schema=schema)
