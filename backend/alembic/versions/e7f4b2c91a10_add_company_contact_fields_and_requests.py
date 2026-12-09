"""Add contact fields to companies table and create platform_company_requests table."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e7f4b2c91a10"
down_revision: Union[str, None] = "14c41774b000"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "companies" in existing_tables:
        cols = {c["name"] for c in inspector.get_columns("companies")}
        if "contact_person" not in cols:
            op.add_column("companies", sa.Column("contact_person", sa.String(length=255), nullable=True))
        if "contact_email" not in cols:
            op.add_column("companies", sa.Column("contact_email", sa.String(length=255), nullable=True))
        if "contact_phone" not in cols:
            op.add_column("companies", sa.Column("contact_phone", sa.String(length=50), nullable=True))
        if "address" not in cols:
            op.add_column("companies", sa.Column("address", sa.String(length=500), nullable=True))

    if "platform_company_requests" not in existing_tables:
        op.create_table(
            "platform_company_requests",
            sa.Column("id", sa.String(length=100), nullable=False),
            sa.Column("company_name", sa.String(length=255), nullable=False),
            sa.Column("requester_name", sa.String(length=255), nullable=False),
            sa.Column("contact_email", sa.String(length=255), nullable=False),
            sa.Column("phone_number", sa.String(length=100), nullable=True),
            sa.Column("message", sa.Text(), nullable=False),
            sa.Column("submitted_at", sa.String(length=32), nullable=True),
            sa.Column("status", sa.String(length=50), nullable=False, server_default="pending"),
            sa.Column("internal_review_notes", sa.Text(), nullable=True),
            sa.Column("last_information_request_date", sa.String(length=32), nullable=True),
            sa.Column("reminder_history", sa.JSON(), nullable=True),
            sa.Column("history", sa.JSON(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_platform_company_requests_contact_email", "platform_company_requests", ["contact_email"], unique=False)


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "platform_company_requests" in existing_tables:
        op.drop_index("ix_platform_company_requests_contact_email", table_name="platform_company_requests")
        op.drop_table("platform_company_requests")

    if "companies" in existing_tables:
        cols = {c["name"] for c in inspector.get_columns("companies")}
        for col in ("address", "contact_phone", "contact_email", "contact_person"):
            if col in cols:
                op.drop_column("companies", col)
