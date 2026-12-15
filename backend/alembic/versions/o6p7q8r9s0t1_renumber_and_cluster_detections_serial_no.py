"""Renumber detections.serial_no sequentially (1..N) and cluster table by serial_no."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "o6p7q8r9s0t1"
down_revision: Union[str, None] = "n5o6p7q8r9s0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if bind.dialect.name != "postgresql":
        return

    if "detections" not in set(inspector.get_table_names(schema="public")):
        return

    det_indexes = {idx.get("name") for idx in inspector.get_indexes("detections", schema="public")}

    # 1. Renumber serial_no sequentially 1..N ordered chronologically
    op.execute(
        sa.text("""
            WITH ordered AS (
                SELECT detection_id,
                       ROW_NUMBER() OVER (ORDER BY created_at ASC, serial_no ASC, detection_id ASC) AS new_serial
                FROM public.detections
            )
            UPDATE public.detections d
            SET serial_no = ordered.new_serial
            FROM ordered
            WHERE d.detection_id = ordered.detection_id
        """)
    )

    # 2. Align serial_no sequence to MAX(serial_no)
    op.execute(
        sa.text("""
            SELECT setval(
                '"public".detections_serial_no_seq',
                COALESCE((SELECT MAX(serial_no) FROM public.detections), 1),
                true
            )
        """)
    )

    # 3. Ensure an index on serial_no exists and physically cluster table heap in serial_no order
    if "ix_detections_serial_no" not in det_indexes:
        op.create_index(
            "ix_detections_serial_no",
            "detections",
            ["serial_no"],
            unique=False,
            schema="public",
        )
    op.execute(sa.text("CLUSTER public.detections USING ix_detections_serial_no"))


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.drop_index("ix_detections_serial_no", table_name="detections", schema="public")
