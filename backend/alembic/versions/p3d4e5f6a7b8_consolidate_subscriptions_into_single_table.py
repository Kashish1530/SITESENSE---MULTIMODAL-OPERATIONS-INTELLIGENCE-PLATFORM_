"""Consolidate subscription_plans + subscription_requests + company_subscriptions
into a single `subscription` table holding all of their data, then drop the three
old tables. Other tables are not touched.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "p3d4e5f6a7b8"
down_revision: Union[str, None] = "p2c3d4e5f6a7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing = set(inspector.get_table_names())

    if "subscription" not in existing:
        op.create_table(
            "subscription",
            sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
            sa.Column("company_id", sa.Uuid(as_uuid=True), nullable=False),
            sa.Column("plan_name", sa.String(length=100), nullable=False),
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
            sa.Column("start_date", sa.Date(), nullable=True),
            sa.Column("end_date", sa.Date(), nullable=True),
            sa.Column("approved_by", sa.Uuid(as_uuid=True), nullable=True),
            sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("revoked_by", sa.Uuid(as_uuid=True), nullable=True),
            sa.Column("revocation_reason", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint(
                "status IN ('pending', 'rejected', 'active', 'expired', 'superseded', 'revoked')",
                name="ck_subscription_status",
            ),
            sa.CheckConstraint(
                "billing_cycle IN ('monthly', 'yearly', 'one_time')",
                name="ck_subscription_billing_cycle",
            ),
            sa.CheckConstraint(
                "requested_duration_months IS NULL OR requested_duration_months > 0",
                name="ck_subscription_duration_positive",
            ),
            sa.CheckConstraint(
                "end_date IS NULL OR start_date IS NULL OR end_date >= start_date",
                name="ck_subscription_date_range",
            ),
            sa.ForeignKeyConstraint(
                ["company_id"], ["companies.company_id"], ondelete="CASCADE"
            ),
            sa.ForeignKeyConstraint(
                ["requested_by"], ["users.user_id"], ondelete="SET NULL"
            ),
            sa.ForeignKeyConstraint(
                ["reviewed_by"], ["users.user_id"], ondelete="SET NULL"
            ),
            sa.ForeignKeyConstraint(
                ["approved_by"], ["users.user_id"], ondelete="SET NULL"
            ),
            sa.ForeignKeyConstraint(
                ["revoked_by"], ["users.user_id"], ondelete="SET NULL"
            ),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_subscription_company_id", "subscription", ["company_id"], unique=False)
        op.create_index("ix_subscription_requested_by", "subscription", ["requested_by"], unique=False)
        op.create_index("ix_subscription_status", "subscription", ["status"], unique=False)
        op.create_index("ix_subscription_created_at", "subscription", ["created_at"], unique=False)
        op.create_index(
            "uq_subscription_one_pending_per_company",
            "subscription",
            ["company_id"],
            unique=True,
            postgresql_where=sa.text("status = 'pending'"),
            sqlite_where=sa.text("status = 'pending'"),
        )
        op.create_index(
            "uq_subscription_one_active_per_company",
            "subscription",
            ["company_id"],
            unique=True,
            postgresql_where=sa.text("status = 'active'"),
            sqlite_where=sa.text("status = 'active'"),
        )

        if "subscription_requests" in existing:
            has_subs = "company_subscriptions" in existing
            cs_join = (
                "LEFT JOIN company_subscriptions cs ON cs.request_id = sr.id"
                if has_subs
                else ""
            )
            status_expr = (
                "CASE WHEN cs.id IS NOT NULL THEN cs.status "
                "WHEN sr.status = 'approved' THEN 'active' ELSE sr.status END"
                if has_subs
                else "CASE WHEN sr.status = 'approved' THEN 'active' ELSE sr.status END"
            )
            if has_subs:
                tail = (
                    "cs.start_date, cs.end_date, "
                    "COALESCE(cs.approved_by, CASE WHEN sr.status = 'approved' THEN sr.reviewed_by END), "
                    "cs.revoked_at, cs.revoked_by, cs.revocation_reason, "
                    "sr.created_at, COALESCE(cs.updated_at, sr.updated_at)"
                )
            else:
                tail = (
                    "NULL, NULL, "
                    "CASE WHEN sr.status = 'approved' THEN sr.reviewed_by END, "
                    "NULL, NULL, NULL, sr.created_at, sr.updated_at"
                )
            op.execute(
                f"""
                INSERT INTO subscription (
                    id, company_id, plan_name, requested_by, billing_cycle,
                    requested_duration_months, comments, status, reviewed_by,
                    reviewed_at, rejection_reason, internal_review_note, history,
                    start_date, end_date, approved_by, revoked_at, revoked_by,
                    revocation_reason, created_at, updated_at
                )
                SELECT
                    sr.id, sr.company_id,
                    COALESCE(pl.name, 'SiteSense Subscription'),
                    sr.requested_by, sr.billing_cycle, sr.requested_duration_months,
                    sr.comments, {status_expr}, sr.reviewed_by, sr.reviewed_at,
                    sr.rejection_reason, sr.internal_review_note, sr.history,
                    {tail}
                FROM subscription_requests sr
                LEFT JOIN subscription_plans pl ON pl.id = sr.requested_plan_id
                {cs_join}
                """
            )

            # Orphan company_subscriptions (no linked request) become rows too.
            if has_subs:
                op.execute(
                    """
                    INSERT INTO subscription (
                        id, company_id, plan_name, requested_by, billing_cycle,
                        requested_duration_months, comments, status, reviewed_by,
                        reviewed_at, rejection_reason, internal_review_note, history,
                        start_date, end_date, approved_by, revoked_at, revoked_by,
                        revocation_reason, created_at, updated_at
                    )
                    SELECT
                        cs.id, cs.company_id,
                        COALESCE(pl.name, 'SiteSense Subscription'),
                        NULL, cs.billing_cycle, NULL, NULL, cs.status,
                        cs.approved_by, NULL, NULL, NULL, '[]',
                        cs.start_date, cs.end_date, cs.approved_by,
                        cs.revoked_at, cs.revoked_by, cs.revocation_reason,
                        cs.created_at, cs.updated_at
                    FROM company_subscriptions cs
                    LEFT JOIN subscription_plans pl ON pl.id = cs.plan_id
                    WHERE cs.request_id IS NULL
                    """
                )

    # Drop the three consolidated tables (children first).
    if "company_subscriptions" in existing:
        op.drop_table("company_subscriptions")
    if "subscription_requests" in existing:
        op.drop_table("subscription_requests")
    if "subscription_plans" in existing:
        op.drop_table("subscription_plans")


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing = set(inspector.get_table_names())
    if "subscription" not in existing:
        return

    # Recreate the three tables and split the single table's rows back out.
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
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name", name="uq_subscription_plans_name"),
    )
    op.execute(
        """
        INSERT INTO subscription_plans
            (id, name, description, price, billing_cycle, max_users, max_sites,
             features, duration_months, is_active, created_at, updated_at)
        SELECT '11111111-1111-4111-8111-111111111111', 'SiteSense Subscription',
               'Access to the SiteSense platform.', 0, 'yearly', NULL, NULL,
               '[]', 12, true, MIN(created_at), MAX(updated_at)
        FROM subscription
        """
    )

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
        sa.ForeignKeyConstraint(["company_id"], ["companies.company_id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["requested_plan_id"], ["subscription_plans.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["requested_by"], ["users.user_id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["reviewed_by"], ["users.user_id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.execute(
        """
        INSERT INTO subscription_requests
            (id, company_id, requested_plan_id, requested_by, billing_cycle,
             requested_duration_months, comments, status, reviewed_by, reviewed_at,
             rejection_reason, internal_review_note, history, created_at, updated_at)
        SELECT id, company_id, '11111111-1111-4111-8111-111111111111', requested_by,
               billing_cycle, requested_duration_months, comments,
               CASE WHEN status IN ('active', 'expired', 'superseded', 'revoked')
                    THEN 'approved' ELSE status END,
               reviewed_by, reviewed_at, rejection_reason, internal_review_note,
               history, created_at, updated_at
        FROM subscription
        """
    )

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
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("revocation_reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["company_id"], ["companies.company_id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["plan_id"], ["subscription_plans.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["request_id"], ["subscription_requests.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["approved_by"], ["users.user_id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["revoked_by"], ["users.user_id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("request_id", name="uq_company_subscriptions_request_id"),
    )
    op.execute(
        """
        INSERT INTO company_subscriptions
            (id, company_id, plan_id, request_id, status, billing_cycle,
             start_date, end_date, approved_by, revoked_at, revoked_by,
             revocation_reason, created_at, updated_at)
        SELECT id, company_id, '11111111-1111-4111-8111-111111111111', id, status,
               billing_cycle, start_date, end_date, approved_by,
               revoked_at, revoked_by, revocation_reason, created_at, updated_at
        FROM subscription
        WHERE status IN ('active', 'expired', 'superseded', 'revoked')
          AND start_date IS NOT NULL AND end_date IS NOT NULL
        """
    )

    op.drop_table("subscription")
