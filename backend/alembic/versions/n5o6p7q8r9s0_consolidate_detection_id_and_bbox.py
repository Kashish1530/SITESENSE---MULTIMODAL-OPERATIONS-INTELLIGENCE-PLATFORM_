"""Consolidate detections id/detections_id into detection_id PK and backfill bounding_box and message_id."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "n5o6p7q8r9s0"
down_revision: Union[str, None] = "m4n5o6p7q8r9"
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
        # 1. Consolidate id + detections_id into a single detection_id primary key column
        if "detection_id" not in det_cols and "id" in det_cols:
            if "detections_id" in det_cols:
                op.execute(
                    sa.text(
                        "UPDATE public.detections SET id = COALESCE(id, detections_id, gen_random_uuid())"
                    )
                )
                op.execute(
                    sa.text("ALTER TABLE public.detections DROP COLUMN IF EXISTS detections_id")
                )
            op.execute(sa.text("ALTER TABLE public.detections RENAME COLUMN id TO detection_id"))
        elif "detection_id" in det_cols:
            if "id" in det_cols:
                op.execute(
                    sa.text(
                        "UPDATE public.detections SET detection_id = COALESCE(detection_id, id, gen_random_uuid())"
                    )
                )
                op.execute(sa.text("ALTER TABLE public.detections DROP COLUMN IF EXISTS id"))
            if "detections_id" in det_cols:
                op.execute(
                    sa.text("ALTER TABLE public.detections DROP COLUMN IF EXISTS detections_id")
                )

        # Ensure detection_id is NOT NULL DEFAULT gen_random_uuid() and primary key
        op.execute(
            sa.text("""
                UPDATE public.detections
                SET detection_id = gen_random_uuid()
                WHERE detection_id IS NULL
            """)
        )
        op.execute(
            sa.text("""
                ALTER TABLE public.detections
                ALTER COLUMN detection_id SET NOT NULL,
                ALTER COLUMN detection_id SET DEFAULT gen_random_uuid()
            """)
        )
        pk = inspector.get_pk_constraint("detections", schema="public")
        pk_cols = list((pk or {}).get("constrained_columns") or [])
        if pk_cols != ["detection_id"]:
            pk_name = (pk or {}).get("name")
            if pk_name:
                op.execute(
                    sa.text(f'ALTER TABLE public.detections DROP CONSTRAINT IF EXISTS "{pk_name}"')
                )
            op.execute(
                sa.text(
                    "ALTER TABLE public.detections ADD CONSTRAINT detections_pkey PRIMARY KEY (detection_id)"
                )
            )

        # 2. Drop redundant duplicate frame_number column (frame_no is canonical)
        if "frame_number" in det_cols:
            op.execute(
                sa.text("""
                    UPDATE public.detections
                    SET frame_no = COALESCE(frame_no, frame_number, 0)
                    WHERE frame_no IS NULL
                """)
            )
            op.execute(sa.text("ALTER TABLE public.detections DROP COLUMN IF EXISTS frame_number"))

        # 3. Backfill bounding_box from metadata->'bbox' and clean defaults across columns
        op.execute(
            sa.text("""
                UPDATE public.detections
                SET bounding_box = metadata->'bbox'
                WHERE bounding_box IS NULL
                  AND metadata IS NOT NULL
                  AND metadata ? 'bbox'
                  AND jsonb_typeof(metadata->'bbox') = 'array'
            """)
        )
        op.execute(
            sa.text("""
                UPDATE public.detections
                SET bounding_box = COALESCE(bounding_box, '[]'::jsonb),
                    frame_no = COALESCE(frame_no, 0),
                    timestamp_seconds = COALESCE(timestamp_seconds, 0.0),
                    model_version = COALESCE(NULLIF(model_version, ''), 'yolo11s_sitesense_best3'),
                    zone = COALESCE(NULLIF(TRIM(zone), ''), 'General Site Area')
            """)
        )

        # 4. Link chat-sourced media & detections with matching chat_messages.chat_message_id
        op.execute(
            sa.text("""
                UPDATE public.chat_messages cm
                SET attached_media_id = match.media_id
                FROM (
                    SELECT DISTINCT ON (c.chat_message_id)
                        c.chat_message_id,
                        m.media_id
                    FROM public.chat_messages c
                    JOIN public.media m
                      ON m.source = 'chat_messages'
                     AND m.metadata->>'chat_session_id' = c.session_id::text
                     AND ABS(EXTRACT(EPOCH FROM (m.created_at - c.started_at))) <= 600
                    WHERE c.attached_media_id IS NULL
                      AND c.route = 'multimodal'
                    ORDER BY c.chat_message_id, ABS(EXTRACT(EPOCH FROM (m.created_at - c.started_at))) ASC
                ) AS match
                WHERE cm.chat_message_id = match.chat_message_id
                  AND cm.attached_media_id IS NULL
            """)
        )
        op.execute(
            sa.text("""
                UPDATE public.media m
                SET chat_message_id = cm.chat_message_id
                FROM public.chat_messages cm
                WHERE m.chat_message_id IS NULL
                  AND cm.attached_media_id = m.media_id
            """)
        )
        op.execute(
            sa.text("""
                UPDATE public.detections d
                SET message_id = COALESCE(
                    m.chat_message_id,
                    (
                        SELECT cm.chat_message_id
                        FROM public.chat_messages cm
                        WHERE cm.attached_media_id = d.media_id
                        ORDER BY cm.started_at DESC
                        LIMIT 1
                    ),
                    (
                        SELECT cm.chat_message_id
                        FROM public.chat_messages cm
                        WHERE cm.session_id::text = m.metadata->>'chat_session_id'
                          AND ABS(EXTRACT(EPOCH FROM (d.created_at - cm.started_at))) <= 600
                        ORDER BY (CASE WHEN cm.route = 'multimodal' THEN 0 ELSE 1 END),
                                 ABS(EXTRACT(EPOCH FROM (d.created_at - cm.started_at))) ASC
                        LIMIT 1
                    )
                )
                FROM public.media m
                WHERE d.media_id = m.media_id
                  AND d.message_id IS NULL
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
    else:
        with op.batch_alter_table("detections") as batch_op:
            if "detection_id" not in det_cols and "id" in det_cols:
                batch_op.alter_column("id", new_column_name="detection_id")
            if "bounding_box" not in det_cols:
                batch_op.add_column(sa.Column("bounding_box", sa.JSON(), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(sa.text("ALTER TABLE public.detections RENAME COLUMN detection_id TO id"))
