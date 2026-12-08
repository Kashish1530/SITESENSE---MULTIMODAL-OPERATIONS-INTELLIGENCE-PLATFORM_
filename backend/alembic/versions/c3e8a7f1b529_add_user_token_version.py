"""Add token versioning to users for access token invalidation."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c3e8a7f1b529"
down_revision: Union[str, None] = "a12f6c9d4e21"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("token_version", sa.Integer(), server_default="0", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("users", "token_version")
