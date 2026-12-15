"""Add per-detection agent report columns to reports (Feature 4.12)."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "q4e5f6a7b8c9"
down_revision: Union[str, None] = "p3d4e5f6a7b8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("reports"):
        return

    cols = {c["name"] for c in inspector.get_columns("reports")}
    is_pg = bind.dialect.name == "postgresql"
    json_type = postgresql.JSONB(astext_type=sa.Text()) if is_pg else sa.JSON()

    if "detection_id" not in cols:
        op.add_column("reports", sa.Column("detection_id", sa.Uuid(as_uuid=True), nullable=True))
        if is_pg:
            op.create_foreign_key(
                "fk_reports_detection_id",
                "reports",
                "detections",
                ["detection_id"],
                ["detection_id"],
                ondelete="CASCADE",
            )
        op.create_index("ix_reports_detection_id", "reports", ["detection_id"], unique=False)

    if "policy_reference" not in cols:
        op.add_column("reports", sa.Column("policy_reference", sa.Text(), nullable=True))

    if "evidence" not in cols:
        op.add_column("reports", sa.Column("evidence", json_type, nullable=True))

    if "agent_run_trace" not in cols:
        op.add_column("reports", sa.Column("agent_run_trace", json_type, nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("reports"):
        return

    cols = {c["name"] for c in inspector.get_columns("reports")}
    is_pg = bind.dialect.name == "postgresql"

    if "agent_run_trace" in cols:
        op.drop_column("reports", "agent_run_trace")
    if "evidence" in cols:
        op.drop_column("reports", "evidence")
    if "policy_reference" in cols:
        op.drop_column("reports", "policy_reference")
    if "detection_id" in cols:
        op.drop_index("ix_reports_detection_id", table_name="reports")
        if is_pg:
            op.drop_constraint("fk_reports_detection_id", "reports", type_="foreignkey")
        op.drop_column("reports", "detection_id")
