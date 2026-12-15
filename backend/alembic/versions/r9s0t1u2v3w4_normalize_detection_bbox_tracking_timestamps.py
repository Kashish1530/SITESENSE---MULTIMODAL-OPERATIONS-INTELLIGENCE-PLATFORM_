"""Normalize detections bounding_box (no []), frame_no, track_id, timestamp_seconds, and drop duplicate id."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "r9s0t1u2v3w4"
down_revision: Union[str, None] = "q8r9s0t1u2v3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    is_pg = bind.dialect.name == "postgresql"
    schema = "public" if is_pg else None

    if "detections" not in set(inspector.get_table_names(schema=schema)):
        return

    det_cols = {c["name"] for c in inspector.get_columns("detections", schema=schema)}

    if is_pg:
        # 1. Ensure timestamp_seconds exists
        if "timestamp_seconds" not in det_cols:
            op.add_column(
                "detections",
                sa.Column("timestamp_seconds", sa.Float(), server_default="0.0", nullable=True),
                schema="public",
            )

        # 2. Drop redundant duplicate `id` column if `detection_id` is already present and no FK depends on `id`
        if "id" in det_cols and "detection_id" in det_cols:
            op.execute(
                sa.text(
                    "UPDATE public.detections SET detection_id = COALESCE(detection_id, id) WHERE detection_id IS NULL"
                )
            )
            op.execute(sa.text("ALTER TABLE public.detections DROP COLUMN IF EXISTS id"))

        # 3. Drop duplicate unique constraint on detection_id if uq_detections_detection_id already covers it
        uniques = {uq.get("name") for uq in inspector.get_unique_constraints("detections", schema="public")}
        if "detections_id_key" in uniques and "uq_detections_detection_id" in uniques:
            op.execute(sa.text("ALTER TABLE public.detections DROP CONSTRAINT IF EXISTS detections_id_key"))

        # 4. Never keep [] or invalid arrays in bounding_box: set unrecoverable non-4-element values to NULL
        op.execute(
            sa.text("""
                UPDATE public.detections
                SET bounding_box = NULL
                WHERE bounding_box IS NOT NULL
                  AND (
                    jsonb_typeof(bounding_box::jsonb) <> 'array'
                    OR jsonb_array_length(bounding_box::jsonb) <> 4
                  )
            """)
        )

        # 5. Backfill timestamp_seconds, frame_no, track_id, created_at, user_id so they are never NULL
        op.execute(
            sa.text("""
                UPDATE public.detections
                SET timestamp_seconds = COALESCE(
                    timestamp_seconds,
                    NULLIF(metadata->>'timestamp_seconds', '')::double precision,
                    NULLIF(metadata->>'timestamp_sec', '')::double precision,
                    0.0
                )
                WHERE timestamp_seconds IS NULL
            """)
        )
        op.execute(
            sa.text("""
                UPDATE public.detections
                SET frame_no = COALESCE(
                    frame_no,
                    NULLIF(metadata->>'frame_no', '')::integer,
                    0
                )
                WHERE frame_no IS NULL
            """)
        )
        op.execute(
            sa.text("""
                WITH ranked AS (
                    SELECT d.detection_id,
                           COALESCE(
                               NULLIF(d.metadata->>'track_id', '')::integer,
                               (
                                   COALESCE(
                                       (
                                           SELECT MAX(d2.track_id)
                                           FROM public.detections d2
                                           WHERE d2.media_id = d.media_id AND d2.track_id IS NOT NULL
                                       ),
                                       0
                                   )
                                   + ROW_NUMBER() OVER (
                                       PARTITION BY d.media_id
                                       ORDER BY d.confidence DESC, d.serial_no ASC, d.detection_id ASC
                                   )
                               )
                           ) AS new_track_id
                    FROM public.detections d
                    WHERE d.track_id IS NULL
                )
                UPDATE public.detections d
                SET track_id = ranked.new_track_id
                FROM ranked
                WHERE d.detection_id = ranked.detection_id
            """)
        )
        op.execute(
            sa.text("""
                UPDATE public.detections
                SET created_at = CURRENT_TIMESTAMP
                WHERE created_at IS NULL
            """)
        )
        op.execute(
            sa.text("""
                UPDATE public.detections d
                SET user_id = COALESCE(
                    m.uploaded_by,
                    (SELECT cm.user_id FROM public.chat_messages cm WHERE cm.chat_message_id = d.message_id),
                    (SELECT cs.user_id FROM public.chat_sessions cs WHERE cs.id::text = m.metadata->>'chat_session_id'),
                    (SELECT i.user_id FROM public.inspections i WHERE i.inspection_id = m.inspection_id)
                )
                FROM public.media m
                WHERE d.media_id = m.media_id
                  AND d.user_id IS NULL
            """)
        )

        # 6. Enforce NOT NULL + defaults on tracking & timestamp columns
        op.execute(
            sa.text("""
                ALTER TABLE public.detections
                ALTER COLUMN timestamp_seconds SET DEFAULT 0.0,
                ALTER COLUMN timestamp_seconds SET NOT NULL,
                ALTER COLUMN frame_no SET DEFAULT 0,
                ALTER COLUMN frame_no SET NOT NULL,
                ALTER COLUMN track_id SET DEFAULT 0,
                ALTER COLUMN track_id SET NOT NULL,
                ALTER COLUMN created_at SET DEFAULT CURRENT_TIMESTAMP,
                ALTER COLUMN created_at SET NOT NULL
            """)
        )

        # 7. Renumber serial_no sequentially 1..N and re-cluster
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
        op.execute(sa.text("CLUSTER public.detections USING detections_pkey"))
    else:
        with op.batch_alter_table("detections") as batch_op:
            if "timestamp_seconds" not in det_cols:
                batch_op.add_column(sa.Column("timestamp_seconds", sa.Float(), server_default="0.0", nullable=False))
        op.execute(sa.text("UPDATE detections SET frame_no = 0 WHERE frame_no IS NULL"))
        op.execute(sa.text("UPDATE detections SET track_id = 0 WHERE track_id IS NULL"))
        op.execute(sa.text("UPDATE detections SET timestamp_seconds = 0.0 WHERE timestamp_seconds IS NULL"))


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(
            sa.text("""
                ALTER TABLE public.detections
                ALTER COLUMN timestamp_seconds DROP NOT NULL,
                ALTER COLUMN frame_no DROP NOT NULL,
                ALTER COLUMN track_id DROP NOT NULL
            """)
        )
