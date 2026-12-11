"""Allow Super Admins to revoke subscriptions and change their dates.

Adds revoked_at / revoked_by / revocation_reason to company_subscriptions and
extends the status check constraint with 'revoked'.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "p2c3d4e5f6a7"
down_revision: Union[str, None] = "p1b2c3d4e5f6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "company_subscriptions" not in inspector.get_table_names():
        return

    columns = {c["name"] for c in inspector.get_columns("company_subscriptions")}
    if "revoked_at" not in columns:
        op.add_column(
            "company_subscriptions",
            sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        )
    if "revoked_by" not in columns:
        op.add_column(
            "company_subscriptions",
            sa.Column("revoked_by", sa.Uuid(as_uuid=True), nullable=True),
        )
        if bind.dialect.name == "postgresql":
            op.create_foreign_key(
                "fk_company_subscriptions_revoked_by",
                "company_subscriptions",
                "users",
                ["revoked_by"],
                ["user_id"],
                ondelete="SET NULL",
            )
    if "revocation_reason" not in columns:
        op.add_column(
            "company_subscriptions",
            sa.Column("revocation_reason", sa.Text(), nullable=True),
        )

    if bind.dialect.name == "postgresql":
        op.drop_constraint(
            "ck_company_subscriptions_status",
            "company_subscriptions",
            type_="check",
        )
        op.create_check_constraint(
            "ck_company_subscriptions_status",
            "company_subscriptions",
            "status IN ('active', 'expired', 'superseded', 'revoked')",
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "company_subscriptions" not in inspector.get_table_names():
        return

    if bind.dialect.name == "postgresql":
        op.drop_constraint(
            "ck_company_subscriptions_status",
            "company_subscriptions",
            type_="check",
        )
        op.create_check_constraint(
            "ck_company_subscriptions_status",
            "company_subscriptions",
            "status IN ('active', 'expired', 'superseded')",
        )

    columns = {c["name"] for c in inspector.get_columns("company_subscriptions")}
    if "revoked_by" in columns:
        op.drop_constraint(
            "fk_company_subscriptions_revoked_by",
            "company_subscriptions",
            type_="foreignkey",
        )
        op.drop_column("company_subscriptions", "revoked_by")
    if "revocation_reason" in columns:
        op.drop_column("company_subscriptions", "revocation_reason")
    if "revoked_at" in columns:
        op.drop_column("company_subscriptions", "revoked_at")
