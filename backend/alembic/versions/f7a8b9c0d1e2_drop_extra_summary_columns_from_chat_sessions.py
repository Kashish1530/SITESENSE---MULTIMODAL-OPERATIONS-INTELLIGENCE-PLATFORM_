"""Drop extra summary tracking columns from chat_sessions, keeping is_active, updated_at, and summary_status."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f7a8b9c0d1e2"
down_revision: Union[str, None] = "e6f7a8b9c0d1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_DROP_COLS = (
    "summary_generated_at",
    "summary_source_updated_at",
    "summary_generation_started_at",
    "summary_attempts",
    "summary_error",
)


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    cols = {c["name"] for c in inspector.get_columns("chat_sessions", schema="public")}
    for col in _DROP_COLS:
        if col in cols:
            op.drop_column("chat_sessions", col, schema="public")


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    cols = {c["name"] for c in inspector.get_columns("chat_sessions", schema="public")}
    if "summary_generated_at" not in cols:
        op.add_column("chat_sessions", sa.Column("summary_generated_at", sa.DateTime(timezone=True), nullable=True), schema="public")
    if "summary_source_updated_at" not in cols:
        op.add_column("chat_sessions", sa.Column("summary_source_updated_at", sa.DateTime(timezone=True), nullable=True), schema="public")
    if "summary_generation_started_at" not in cols:
        op.add_column("chat_sessions", sa.Column("summary_generation_started_at", sa.DateTime(timezone=True), nullable=True), schema="public")
    if "summary_attempts" not in cols:
        op.add_column("chat_sessions", sa.Column("summary_attempts", sa.Integer(), server_default="0", nullable=False), schema="public")
    if "summary_error" not in cols:
        op.add_column("chat_sessions", sa.Column("summary_error", sa.Text(), nullable=True), schema="public")

