
"""Create one-time account setup tokens."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a12f6c9d4e21"
down_revision: Union[str, None] = "b7c9e2a41d63"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "account_setup_tokens",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.user_id"],
            name="fk_account_setup_tokens_user_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_index(
        "ix_account_setup_tokens_user_id",
        "account_setup_tokens",
        ["user_id"],
        unique=False,
    )

    op.create_index(
        "ix_account_setup_tokens_token_hash",
        "account_setup_tokens",
        ["token_hash"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_account_setup_tokens_token_hash",
        table_name="account_setup_tokens",
    )
    op.drop_index(
        "ix_account_setup_tokens_user_id",
        table_name="account_setup_tokens",
    )
    op.drop_table("account_setup_tokens")
