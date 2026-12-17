"""Add durable queryable audit events for API, agent, review and config actions."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b4c5d6e7f8a9"
down_revision: Union[str, Sequence[str], None] = "a3b4c5d6e7f8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "audit_events" in inspector.get_table_names():
        return
    op.create_table(
        "audit_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("action", sa.String(length=100), nullable=False),
        sa.Column("target_type", sa.String(length=100), nullable=True),
        sa.Column("target_id", sa.String(length=128), nullable=True),
        sa.Column("site_id", sa.Uuid(), nullable=True),
        sa.Column("company_id", sa.Uuid(), nullable=True),
        sa.Column("actor_id", sa.Uuid(), nullable=True),
        sa.Column("actor_email", sa.String(length=255), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["actor_id"], ["users.user_id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["company_id"], ["companies.company_id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["site_id"], ["sites.site_id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    for name, column in (
        ("ix_audit_events_action", "action"),
        ("ix_audit_events_target_id", "target_id"),
        ("ix_audit_events_site_id", "site_id"),
        ("ix_audit_events_company_id", "company_id"),
        ("ix_audit_events_actor_id", "actor_id"),
        ("ix_audit_events_occurred_at", "occurred_at"),
    ):
        op.create_index(name, "audit_events", [column], unique=False)


def downgrade() -> None:
    op.drop_table("audit_events")
