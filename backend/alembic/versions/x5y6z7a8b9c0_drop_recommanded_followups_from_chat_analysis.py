"""Drop unused recommanded_followups column from chat_analysis."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "x5y6z7a8b9c0"
down_revision: Union[str, None] = "w4x5y6z7a8b9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    schema = "public" if bind.dialect.name == "postgresql" else None
    cols = {c["name"] for c in inspector.get_columns("chat_analysis", schema=schema)}
    if "recommanded_followups" in cols:
        op.drop_column("chat_analysis", "recommanded_followups", schema=schema)


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    is_pg = bind.dialect.name == "postgresql"
    schema = "public" if is_pg else None
    cols = {c["name"] for c in inspector.get_columns("chat_analysis", schema=schema)}
    if "recommanded_followups" not in cols:
        col_type = postgresql.JSONB(astext_type=sa.Text()) if is_pg else sa.JSON()
        op.add_column(
            "chat_analysis",
            sa.Column("recommanded_followups", col_type, nullable=True),
            schema=schema,
        )
