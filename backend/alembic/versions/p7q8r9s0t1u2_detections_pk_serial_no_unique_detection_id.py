"""Keep detections_pkey on serial_no for sequential default UI ordering with detection_id NOT NULL UNIQUE."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "p7q8r9s0t1u2"
down_revision: Union[str, None] = "o6p7q8r9s0t1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if bind.dialect.name != "postgresql":
        return

    if "detections" not in set(inspector.get_table_names(schema="public")):
        return

    # 1. Re-ensure contiguous 1..N serial_no ordering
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
    op.execute(
        sa.text("""
            SELECT setval(
                '"public".detections_serial_no_seq',
                COALESCE((SELECT MAX(serial_no) FROM public.detections), 1),
                true
            )
        """)
    )

    # 2. Switch primary key to serial_no (so Neon Tables & default PK scans sort 1..N)
    #    while keeping detection_id NOT NULL UNIQUE
    pk = inspector.get_pk_constraint("detections", schema="public")
    pk_cols = list((pk or {}).get("constrained_columns") or [])
    if pk_cols != ["serial_no"]:
        pk_name = (pk or {}).get("name")
        if pk_name:
            op.execute(
                sa.text(f'ALTER TABLE public.detections DROP CONSTRAINT IF EXISTS "{pk_name}"')
            )
        op.execute(
            sa.text(
                "ALTER TABLE public.detections ADD CONSTRAINT detections_pkey PRIMARY KEY (serial_no)"
            )
        )

    uniques = {uq.get("name") for uq in inspector.get_unique_constraints("detections", schema="public")}
    if "uq_detections_detection_id" not in uniques:
        op.create_unique_constraint(
            "uq_detections_detection_id",
            "detections",
            ["detection_id"],
            schema="public",
        )

    op.execute(sa.text("CLUSTER public.detections USING detections_pkey"))


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.drop_constraint("uq_detections_detection_id", "detections", schema="public", type_="unique")
        op.execute(sa.text("ALTER TABLE public.detections DROP CONSTRAINT IF EXISTS detections_pkey"))
        op.execute(
            sa.text(
                "ALTER TABLE public.detections ADD CONSTRAINT detections_pkey PRIMARY KEY (detection_id)"
            )
        )
