"""Create subscription plans, subscription requests, and company subscriptions.

Seeds baseline plans (configurable afterwards by Super Admins via the platform API).
"""

import uuid
from datetime import datetime, timezone
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "p1b2c3d4e5f6"
down_revision: Union[str, None] = "o0d1e2f3a4b5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "subscription_plans" not in existing_tables:
        op.create_table(
            "subscription_plans",
            sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
            sa.Column("name", sa.String(length=100), nullable=False),
            sa.Column("description", sa.Text(), nullable=False),
            sa.Column("price", sa.Numeric(precision=12, scale=2), nullable=False),
            sa.Column("billing_cycle", sa.String(length=20), nullable=False),
            sa.Column("max_users", sa.Integer(), nullable=True),
            sa.Column("max_sites", sa.Integer(), nullable=True),
            sa.Column("features", sa.JSON(), nullable=False),
            sa.Column("duration_months", sa.Integer(), nullable=False),
            sa.Column("is_active", sa.Boolean(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint("price >= 0", name="ck_subscription_plans_price_nonnegative"),
            sa.CheckConstraint(
                "billing_cycle IN ('monthly', 'yearly', 'one_time')",
                name="ck_subscription_plans_billing_cycle",
            ),
            sa.CheckConstraint(
                "duration_months > 0", name="ck_subscription_plans_duration_positive"
            ),
            sa.CheckConstraint(
                "max_users IS NULL OR max_users >= 0",
                name="ck_subscription_plans_max_users_nonnegative",
            ),
            sa.CheckConstraint(
                "max_sites IS NULL OR max_sites >= 0",
                name="ck_subscription_plans_max_sites_nonnegative",
            ),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("name", name="uq_subscription_plans_name"),
        )
        op.create_index(
            "ix_subscription_plans_name", "subscription_plans", ["name"], unique=True
        )

    if "subscription_requests" not in existing_tables:
        op.create_table(
            "subscription_requests",
            sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
            sa.Column("company_id", sa.Uuid(as_uuid=True), nullable=False),
            sa.Column("requested_plan_id", sa.Uuid(as_uuid=True), nullable=False),
            sa.Column("requested_by", sa.Uuid(as_uuid=True), nullable=True),
            sa.Column("billing_cycle", sa.String(length=20), nullable=False),
            sa.Column("requested_duration_months", sa.Integer(), nullable=True),
            sa.Column("comments", sa.Text(), nullable=True),
            sa.Column("status", sa.String(length=20), nullable=False),
            sa.Column("reviewed_by", sa.Uuid(as_uuid=True), nullable=True),
            sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("rejection_reason", sa.Text(), nullable=True),
            sa.Column("internal_review_note", sa.Text(), nullable=True),
            sa.Column("history", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint(
                "status IN ('pending', 'approved', 'rejected')",
                name="ck_subscription_requests_status",
            ),
            sa.CheckConstraint(
                "billing_cycle IN ('monthly', 'yearly', 'one_time')",
                name="ck_subscription_requests_billing_cycle",
            ),
            sa.CheckConstraint(
                "requested_duration_months IS NULL OR requested_duration_months > 0",
                name="ck_subscription_requests_duration_positive",
            ),
            sa.ForeignKeyConstraint(
                ["company_id"], ["companies.company_id"], ondelete="CASCADE"
            ),
            sa.ForeignKeyConstraint(
                ["requested_plan_id"], ["subscription_plans.id"], ondelete="RESTRICT"
            ),
            sa.ForeignKeyConstraint(
                ["requested_by"], ["users.user_id"], ondelete="SET NULL"
            ),
            sa.ForeignKeyConstraint(
                ["reviewed_by"], ["users.user_id"], ondelete="SET NULL"
            ),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index(
            "ix_subscription_requests_company_id",
            "subscription_requests",
            ["company_id"],
            unique=False,
        )
        op.create_index(
            "ix_subscription_requests_requested_plan_id",
            "subscription_requests",
            ["requested_plan_id"],
            unique=False,
        )
        op.create_index(
            "ix_subscription_requests_requested_by",
            "subscription_requests",
            ["requested_by"],
            unique=False,
        )
        op.create_index(
            "ix_subscription_requests_status", "subscription_requests", ["status"], unique=False
        )
        op.create_index(
            "ix_subscription_requests_created_at",
            "subscription_requests",
            ["created_at"],
            unique=False,
        )
        op.create_index(
            "uq_subscription_requests_one_pending_per_company",
            "subscription_requests",
            ["company_id"],
            unique=True,
            postgresql_where=sa.text("status = 'pending'"),
            sqlite_where=sa.text("status = 'pending'"),
        )

    if "company_subscriptions" not in existing_tables:
        op.create_table(
            "company_subscriptions",
            sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
            sa.Column("company_id", sa.Uuid(as_uuid=True), nullable=False),
            sa.Column("plan_id", sa.Uuid(as_uuid=True), nullable=False),
            sa.Column("request_id", sa.Uuid(as_uuid=True), nullable=True),
            sa.Column("status", sa.String(length=20), nullable=False),
            sa.Column("billing_cycle", sa.String(length=20), nullable=False),
            sa.Column("start_date", sa.Date(), nullable=False),
            sa.Column("end_date", sa.Date(), nullable=False),
            sa.Column("approved_by", sa.Uuid(as_uuid=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint(
                "status IN ('active', 'expired', 'superseded')",
                name="ck_company_subscriptions_status",
            ),
            sa.CheckConstraint(
                "end_date >= start_date", name="ck_company_subscriptions_date_range"
            ),
            sa.ForeignKeyConstraint(
                ["company_id"], ["companies.company_id"], ondelete="CASCADE"
            ),
            sa.ForeignKeyConstraint(
                ["plan_id"], ["subscription_plans.id"], ondelete="RESTRICT"
            ),
            sa.ForeignKeyConstraint(
                ["request_id"], ["subscription_requests.id"], ondelete="SET NULL"
            ),
            sa.ForeignKeyConstraint(
                ["approved_by"], ["users.user_id"], ondelete="SET NULL"
            ),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("request_id", name="uq_company_subscriptions_request_id"),
        )
        op.create_index(
            "ix_company_subscriptions_company_id",
            "company_subscriptions",
            ["company_id"],
            unique=False,
        )
        op.create_index(
            "ix_company_subscriptions_plan_id",
            "company_subscriptions",
            ["plan_id"],
            unique=False,
        )
        op.create_index(
            "ix_company_subscriptions_status", "company_subscriptions", ["status"], unique=False
        )
        op.create_index(
            "uq_company_subscriptions_one_active_per_company",
            "company_subscriptions",
            ["company_id"],
            unique=True,
            postgresql_where=sa.text("status = 'active'"),
            sqlite_where=sa.text("status = 'active'"),
        )

    # Seed baseline plans only when no plan with that name exists yet.
    now = _now()
    existing_names = {
        row[0]
        for row in bind.execute(sa.text("SELECT name FROM subscription_plans")).fetchall()
    }
    # Exactly one subscription exists: companies either have it (approved by a
    # Super Admin) and can use SiteSense, or they do not. No paid plans.
    seed_plans = [
        {
            "id": uuid.UUID("11111111-1111-4111-8111-111111111111"),
            "name": "SiteSense Subscription",
            "description": "Access to the SiteSense platform. Activated by a Super Admin after approval. No payment is required.",
            "price": 0,
            "billing_cycle": "yearly",
            "max_users": None,
            "max_sites": None,
            "features": ["Full SiteSense access"],
            "duration_months": 12,
            "is_active": True,
            "created_at": now,
            "updated_at": now,
        },
    ]
    to_seed = [p for p in seed_plans if p["name"] not in existing_names]
    if to_seed:
        plans_table = sa.table(
            "subscription_plans",
            sa.column("id", sa.Uuid(as_uuid=True)),
            sa.column("name", sa.String()),
            sa.column("description", sa.Text()),
            sa.column("price", sa.Numeric(precision=12, scale=2)),
            sa.column("billing_cycle", sa.String()),
            sa.column("max_users", sa.Integer()),
            sa.column("max_sites", sa.Integer()),
            sa.column("features", sa.JSON()),
            sa.column("duration_months", sa.Integer()),
            sa.column("is_active", sa.Boolean()),
            sa.column("created_at", sa.DateTime(timezone=True)),
            sa.column("updated_at", sa.DateTime(timezone=True)),
        )
        op.bulk_insert(plans_table, to_seed)


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "company_subscriptions" in existing_tables:
        op.drop_index(
            "uq_company_subscriptions_one_active_per_company",
            table_name="company_subscriptions",
        )
        op.drop_index("ix_company_subscriptions_status", table_name="company_subscriptions")
        op.drop_index("ix_company_subscriptions_plan_id", table_name="company_subscriptions")
        op.drop_index(
            "ix_company_subscriptions_company_id", table_name="company_subscriptions"
        )
        op.drop_table("company_subscriptions")

    if "subscription_requests" in existing_tables:
        op.drop_index(
            "uq_subscription_requests_one_pending_per_company",
            table_name="subscription_requests",
        )
        op.drop_index(
            "ix_subscription_requests_created_at", table_name="subscription_requests"
        )
        op.drop_index("ix_subscription_requests_status", table_name="subscription_requests")
        op.drop_index(
            "ix_subscription_requests_requested_by", table_name="subscription_requests"
        )
        op.drop_index(
            "ix_subscription_requests_requested_plan_id", table_name="subscription_requests"
        )
        op.drop_index(
            "ix_subscription_requests_company_id", table_name="subscription_requests"
        )
        op.drop_table("subscription_requests")

    if "subscription_plans" in existing_tables:
        op.drop_index("ix_subscription_plans_name", table_name="subscription_plans")
        op.drop_table("subscription_plans")
