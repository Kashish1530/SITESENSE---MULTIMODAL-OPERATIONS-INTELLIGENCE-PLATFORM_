"""Make reports.inspection_id nullable and add reports.period and reports.summary columns."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "q8r9s0t1u2v3"
down_revision: Union[str, None] = "p7q8r9s0t1u2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    is_pg = bind.dialect.name == "postgresql"
    schema = "public" if is_pg else None

    if "reports" not in set(inspector.get_table_names(schema=schema)):
        return

    cols = {c["name"]: c for c in inspector.get_columns("reports", schema=schema)}

    if is_pg:
        insp_col = cols.get("inspection_id")
        if insp_col and not insp_col.get("nullable", True):
            op.alter_column(
                "reports",
                "inspection_id",
                existing_type=sa.Uuid(as_uuid=True),
                nullable=True,
                schema="public",
            )
        if "period" not in cols:
            op.add_column(
                "reports",
                sa.Column("period", sa.String(length=20), nullable=True),
                schema="public",
            )
        if "summary" not in cols:
            op.add_column(
                "reports",
                sa.Column("summary", sa.Text(), nullable=True),
                schema="public",
            )
    else:
        with op.batch_alter_table("reports") as batch_op:
            insp_col = cols.get("inspection_id")
            if insp_col and not insp_col.get("nullable", True):
                batch_op.alter_column(
                    "inspection_id",
                    existing_type=sa.Uuid(as_uuid=True),
                    nullable=True,
                )
            if "period" not in cols:
                batch_op.add_column(sa.Column("period", sa.String(length=20), nullable=True))
            if "summary" not in cols:
                batch_op.add_column(sa.Column("summary", sa.Text(), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.drop_column("reports", "summary", schema="public")
        op.drop_column("reports", "period", schema="public")
