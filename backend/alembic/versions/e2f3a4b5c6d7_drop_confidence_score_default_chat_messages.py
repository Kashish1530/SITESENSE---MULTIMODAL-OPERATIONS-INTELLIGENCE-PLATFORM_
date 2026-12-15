"""Drop static 0.90 default on chat_messages.confidence_score (NULL when RAG unused)."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e2f3a4b5c6d7"
down_revision: Union[str, None] = "d1e2f3a4b5c6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"
    schema = "public" if is_pg else None
    if is_pg:
        op.alter_column(
            "chat_messages",
            "confidence_score",
            existing_type=sa.Float(),
            existing_nullable=True,
            server_default=None,
            schema=schema,
        )


def downgrade() -> None:
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"
    schema = "public" if is_pg else None
    if is_pg:
        op.alter_column(
            "chat_messages",
            "confidence_score",
            existing_type=sa.Float(),
            existing_nullable=True,
            server_default=sa.text("0.90"),
            schema=schema,
        )
