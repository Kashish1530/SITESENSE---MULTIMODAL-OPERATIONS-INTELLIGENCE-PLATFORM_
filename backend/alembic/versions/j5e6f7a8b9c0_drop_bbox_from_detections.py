"""Drop bbox column from detections table."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "j5e6f7a8b9c0"
down_revision: Union[str, None] = "i4d5e6f7a8b9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "detections" not in set(inspector.get_table_names()):
        return
    cols = {col["name"] for col in inspector.get_columns("detections")}
    if "bbox" in cols:
        if "postgres" in bind.dialect.name.lower():
            op.execute(sa.text("ALTER TABLE detections DROP COLUMN IF EXISTS bbox"))
        else:
            with op.batch_alter_table("detections") as batch_op:
                batch_op.drop_column("bbox")


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "detections" not in set(inspector.get_table_names()):
        return
    cols = {col["name"] for col in inspector.get_columns("detections")}
    if "bbox" not in cols:
        op.add_column(
            "detections",
            sa.Column("bbox", sa.JSON(), nullable=True),
        )
