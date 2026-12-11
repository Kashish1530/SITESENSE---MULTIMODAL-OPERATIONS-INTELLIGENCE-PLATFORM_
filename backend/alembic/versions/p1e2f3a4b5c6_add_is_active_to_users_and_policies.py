"""Add real is_active boolean columns to users and policies tables for soft deletes."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "p1e2f3a4b5c6"
down_revision: Union[str, None] = "o0d1e2f3a4b5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _ensure_is_active(bind, inspector, table_name: str, is_pg: bool) -> None:
    cols = {c["name"] for c in inspector.get_columns(table_name)}
    if "is_active" not in cols:
        if is_pg:
            bind.execute(
                sa.text(
                    f'ALTER TABLE "{table_name}" ADD COLUMN IF NOT EXISTS is_active BOOLEAN NOT NULL DEFAULT true'
                )
            )
        else:
            op.add_column(
                table_name,
                sa.Column(
                    "is_active",
                    sa.Boolean(),
                    nullable=False,
                    server_default=sa.text("1"),
                ),
            )
    if is_pg:
        bind.execute(
            sa.text(f'UPDATE "{table_name}" SET is_active = true WHERE is_active IS NULL')
        )
    else:
        bind.execute(
            sa.text(f'UPDATE "{table_name}" SET is_active = 1 WHERE is_active IS NULL')
        )


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing = set(inspector.get_table_names())
    is_pg = "postgres" in bind.dialect.name.lower()

    for table_name in ("users", "policies"):
        if table_name in existing:
            _ensure_is_active(bind, inspector, table_name, is_pg)


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing = set(inspector.get_table_names())
    is_pg = "postgres" in bind.dialect.name.lower()

    for table_name in ("policies", "users"):
        if table_name not in existing:
            continue
        cols = {c["name"] for c in inspector.get_columns(table_name)}
        if "is_active" in cols:
            if is_pg:
                bind.execute(sa.text(f'ALTER TABLE "{table_name}" DROP COLUMN IF EXISTS is_active'))
            else:
                with op.batch_alter_table(table_name) as batch_op:
                    batch_op.drop_column("is_active")
