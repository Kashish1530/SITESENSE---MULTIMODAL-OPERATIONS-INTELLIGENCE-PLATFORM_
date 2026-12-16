"""Repair stale jobs and backfill derived site ownership.

This revision also joins the two previously independent Alembic heads so new
revisions have a single downstream parent.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a3b4c5d6e7f8"
down_revision: Union[str, Sequence[str], None] = (
    "j7k8l9m0n1o2",
    "q4e5f6a7b8c9",
)
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


STALE_JOB_AFTER_HOURS = 6


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    is_pg = bind.dialect.name == "postgresql"

    if "tracking_results" in tables and "media" in tables:
        if is_pg:
            op.execute(
                sa.text(
                    """
                    UPDATE tracking_results AS tr
                    SET site_id = COALESCE(m.site_id, i.site_id)
                    FROM media AS m
                    LEFT JOIN inspections AS i ON i.inspection_id = m.inspection_id
                    WHERE tr.media_id = m.media_id
                      AND tr.site_id IS NULL
                      AND COALESCE(m.site_id, i.site_id) IS NOT NULL
                    """
                )
            )
        else:
            op.execute(
                sa.text(
                    """
                    UPDATE tracking_results
                    SET site_id = (
                        SELECT COALESCE(m.site_id, i.site_id)
                        FROM media AS m
                        LEFT JOIN inspections AS i ON i.inspection_id = m.inspection_id
                        WHERE m.media_id = tracking_results.media_id
                    )
                    WHERE site_id IS NULL
                      AND EXISTS (
                        SELECT 1 FROM media AS m
                        LEFT JOIN inspections AS i ON i.inspection_id = m.inspection_id
                        WHERE m.media_id = tracking_results.media_id
                          AND COALESCE(m.site_id, i.site_id) IS NOT NULL
                      )
                    """
                )
            )

    if "media" in tables and "inspections" in tables:
        if is_pg:
            op.execute(
                sa.text(
                    """
                    UPDATE media AS m
                    SET uploaded_by = i.user_id
                    FROM inspections AS i
                    WHERE m.inspection_id = i.inspection_id
                      AND m.uploaded_by IS NULL
                      AND i.user_id IS NOT NULL
                    """
                )
            )
        else:
            op.execute(
                sa.text(
                    """
                    UPDATE media
                    SET uploaded_by = (
                        SELECT i.user_id FROM inspections AS i
                        WHERE i.inspection_id = media.inspection_id
                    )
                    WHERE uploaded_by IS NULL
                      AND inspection_id IS NOT NULL
                      AND EXISTS (
                        SELECT 1 FROM inspections AS i
                        WHERE i.inspection_id = media.inspection_id
                          AND i.user_id IS NOT NULL
                      )
                    """
                )
            )

    if "policies" in tables and "sites" in tables:
        policy_cols = {col["name"] for col in inspector.get_columns("policies")}
        site_cols = {col["name"] for col in inspector.get_columns("sites")}
        if "site_id" in policy_cols and "company_id" in policy_cols and "company_id" in site_cols:
            if is_pg:
                op.execute(
                    sa.text(
                        """
                        UPDATE policies AS p
                        SET company_id = s.company_id
                        FROM sites AS s
                        WHERE p.company_id IS NULL AND p.site_id = s.site_id
                        """
                    )
                )
            else:
                op.execute(
                    sa.text(
                        """
                        UPDATE policies
                        SET company_id = (
                            SELECT s.company_id FROM sites AS s
                            WHERE s.site_id = policies.site_id
                        )
                        WHERE company_id IS NULL AND site_id IS NOT NULL
                        """
                    )
                )
        if "site_id" in policy_cols:
            if is_pg:
                op.drop_column("policies", "site_id")
            else:
                with op.batch_alter_table("policies") as batch_op:
                    batch_op.drop_column("site_id")

    if "jobs" in tables:
        if is_pg:
            op.execute(
                sa.text(
                    """
                    UPDATE jobs
                    SET status = 'failed',
                        progress = 0,
                        error = COALESCE(
                            error,
                            'Processing job exceeded the six-hour stale-job timeout during migration.'
                        ),
                        completed_at = COALESCE(completed_at, CURRENT_TIMESTAMP)
                    WHERE status = 'processing'
                      AND COALESCE(started_at, created_at)
                          < CURRENT_TIMESTAMP - INTERVAL '6 hours'
                    """
                )
            )
        else:
            op.execute(
                sa.text(
                    """
                    UPDATE jobs
                    SET status = 'failed',
                        progress = 0,
                        error = COALESCE(
                            error,
                            'Processing job exceeded the six-hour stale-job timeout during migration.'
                        ),
                        completed_at = COALESCE(completed_at, CURRENT_TIMESTAMP)
                    WHERE status = 'processing'
                      AND datetime(COALESCE(started_at, created_at))
                          < datetime('now', '-6 hours')
                    """
                )
            )

    # This table already exists in the connected database and contains reset
    # request history. Adopt it into the managed schema without dropping or
    # rewriting existing request rows.
    if "password_reset_requests" not in tables and {
        "users",
        "companies",
        "password_reset_tokens",
    }.issubset(tables):
        op.create_table(
            "password_reset_requests",
            sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
            sa.Column("requester_role", sa.String(50), nullable=False),
            sa.Column("approver_role", sa.String(50), nullable=False),
            sa.Column("portal", sa.String(32), server_default="app", nullable=False),
            sa.Column("origin_base_url", sa.String(512), nullable=True),
            sa.Column("status", sa.String(32), server_default="pending", nullable=False),
            sa.Column("rejection_reason", sa.String(500), nullable=True),
            sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
            sa.Column("company_id", sa.Uuid(as_uuid=True), nullable=True),
            sa.Column("reviewed_by_user_id", sa.Uuid(as_uuid=True), nullable=True),
            sa.Column("approved_token_id", sa.Uuid(as_uuid=True), nullable=True),
            sa.ForeignKeyConstraint(
                ["user_id"], ["users.user_id"], ondelete="CASCADE"
            ),
            sa.ForeignKeyConstraint(
                ["company_id"], ["companies.company_id"], ondelete="SET NULL"
            ),
            sa.ForeignKeyConstraint(
                ["reviewed_by_user_id"], ["users.user_id"], ondelete="SET NULL"
            ),
            sa.ForeignKeyConstraint(
                ["approved_token_id"], ["password_reset_tokens.id"], ondelete="SET NULL"
            ),
        )
        for column in ("approver_role", "company_id", "status", "user_id"):
            op.create_index(
                f"ix_password_reset_requests_{column}",
                "password_reset_requests",
                [column],
            )


def downgrade() -> None:
    # Data backfills and stale-job transitions are intentionally retained.
    # Recreating policies.site_id would restore the drift this revision removes.
    pass
