"""Drop legacy user_context_archive column from users table."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB


revision: str = "h9c0d1e2f3a4"
down_revision: Union[str, None] = "g8b9c0d1e2f3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    schema = "public" if bind.dialect.name == "postgresql" else None
    tables = set(inspector.get_table_names(schema=schema))
    if "users" not in tables:
        return

    user_cols = {c["name"] for c in inspector.get_columns("users", schema=schema)}
    if "user_context_archive" in user_cols:
        op.drop_column("users", "user_context_archive", schema=schema)


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    schema = "public" if bind.dialect.name == "postgresql" else None
    tables = set(inspector.get_table_names(schema=schema))
    if "users" not in tables:
        return

    user_cols = {c["name"] for c in inspector.get_columns("users", schema=schema)}
    if "user_context_archive" not in user_cols:
        col_type = JSONB() if bind.dialect.name == "postgresql" else sa.JSON()
        op.add_column(
            "users",
            sa.Column("user_context_archive", col_type, nullable=True),
            schema=schema,
        )
