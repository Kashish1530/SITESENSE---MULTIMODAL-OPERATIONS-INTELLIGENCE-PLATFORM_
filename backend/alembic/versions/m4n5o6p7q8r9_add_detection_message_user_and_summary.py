"""Add detections.message_id, detections.user_id, and detections.summary with Neon backfill."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "m4n5o6p7q8r9"
down_revision: Union[str, None] = "l3a4b5c6d7e8"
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
    det_fks = {fk.get("name") for fk in inspector.get_foreign_keys("detections", schema=schema)}
    det_indexes = {idx.get("name") for idx in inspector.get_indexes("detections", schema=schema)}

    if is_pg:
        if "summary" not in det_cols:
            op.add_column(
                "detections",
                sa.Column("summary", sa.Text(), nullable=True),
                schema="public",
            )
        if "message_id" not in det_cols:
            op.add_column(
                "detections",
                sa.Column("message_id", sa.Uuid(as_uuid=True), nullable=True),
                schema="public",
            )
        if "fk_detections_message_id" not in det_fks:
            op.create_foreign_key(
                "fk_detections_message_id",
                "detections",
                "chat_messages",
                ["message_id"],
                ["chat_message_id"],
                source_schema="public",
                referent_schema="public",
                ondelete="SET NULL",
            )
        if "ix_detections_message_id" not in det_indexes:
            op.create_index(
                "ix_detections_message_id",
                "detections",
                ["message_id"],
                unique=False,
                schema="public",
            )
        if "user_id" not in det_cols:
            op.add_column(
                "detections",
                sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=True),
                schema="public",
            )
        if "fk_detections_user_id" not in det_fks:
            op.create_foreign_key(
                "fk_detections_user_id",
                "detections",
                "users",
                ["user_id"],
                ["user_id"],
                source_schema="public",
                referent_schema="public",
                ondelete="SET NULL",
            )
        if "ix_detections_user_id" not in det_indexes:
            op.create_index(
                "ix_detections_user_id",
                "detections",
                ["user_id"],
                unique=False,
                schema="public",
            )

        # Backfill detections.message_id from media.chat_message_id / chat_messages.attached_media_id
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
                    )
                )
                FROM public.media m
                WHERE d.media_id = m.media_id
                  AND d.message_id IS NULL
            """)
        )
        # Backfill detections.user_id from media.uploaded_by / chat_messages.user_id / inspections.user_id
        op.execute(
            sa.text("""
                UPDATE public.detections d
                SET user_id = COALESCE(
                    m.uploaded_by,
                    (SELECT cm.user_id FROM public.chat_messages cm WHERE cm.chat_message_id = d.message_id),
                    (SELECT i.user_id FROM public.inspections i WHERE i.inspection_id = m.inspection_id)
                )
                FROM public.media m
                WHERE d.media_id = m.media_id
                  AND d.user_id IS NULL
            """)
        )
        # Backfill detections.summary as one consolidated summary per media_id
        op.execute(
            sa.text("""
                WITH per_class AS (
                    SELECT
                        media_id,
                        class_name,
                        COUNT(*) AS cnt,
                        ROUND(MIN(confidence)::numeric, 2) AS min_c,
                        ROUND(MAX(confidence)::numeric, 2) AS max_c
                    FROM public.detections
                    GROUP BY media_id, class_name
                ),
                per_media AS (
                    SELECT
                        d.media_id,
                        COUNT(*) AS total_cnt,
                        STRING_AGG(DISTINCT NULLIF(TRIM(d.zone), ''), ', ') AS zones
                    FROM public.detections d
                    GROUP BY d.media_id
                ),
                class_agg AS (
                    SELECT
                        media_id,
                        STRING_AGG(
                            cnt || ' ' || REPLACE(class_name, '_', ' ') ||
                            CASE
                                WHEN min_c = max_c THEN ' (conf ' || min_c || ')'
                                ELSE ' (conf ' || min_c || '-' || max_c || ')'
                            END,
                            ', '
                            ORDER BY cnt DESC, class_name ASC
                        ) AS class_breakdown
                    FROM per_class
                    GROUP BY media_id
                )
                UPDATE public.detections d
                SET summary = (
                    'Detected ' || pm.total_cnt || ' object' ||
                    CASE WHEN pm.total_cnt = 1 THEN '' ELSE 's' END ||
                    ' (' || ca.class_breakdown || ')' ||
                    CASE WHEN COALESCE(pm.zones, '') <> '' THEN ' in ' || pm.zones ELSE '' END ||
                    '.'
                )
                FROM per_media pm
                JOIN class_agg ca ON ca.media_id = pm.media_id
                WHERE d.media_id = pm.media_id
                  AND (d.summary IS NULL OR d.summary = '')
            """)
        )
        # Mirror single detection summary onto media.metadata->>'detection_summary_text'
        op.execute(
            sa.text("""
                UPDATE public.media m
                SET metadata = COALESCE(m.metadata, '{}'::jsonb) || jsonb_build_object('detection_summary_text', ds.summary)
                FROM (
                    SELECT DISTINCT ON (media_id) media_id, summary
                    FROM public.detections
                    WHERE summary IS NOT NULL AND summary <> ''
                ) ds
                WHERE m.media_id = ds.media_id
                  AND (m.metadata IS NULL OR COALESCE(m.metadata->>'detection_summary_text', '') = '')
            """)
        )
    else:
        with op.batch_alter_table("detections") as batch_op:
            if "summary" not in det_cols:
                batch_op.add_column(sa.Column("summary", sa.Text(), nullable=True))
            if "message_id" not in det_cols:
                batch_op.add_column(sa.Column("message_id", sa.Uuid(as_uuid=True), nullable=True))
            if "user_id" not in det_cols:
                batch_op.add_column(sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.drop_index("ix_detections_user_id", table_name="detections", schema="public")
        op.drop_constraint("fk_detections_user_id", "detections", schema="public", type_="foreignkey")
        op.drop_column("detections", "user_id", schema="public")
        op.drop_index("ix_detections_message_id", table_name="detections", schema="public")
        op.drop_constraint("fk_detections_message_id", "detections", schema="public", type_="foreignkey")
        op.drop_column("detections", "message_id", schema="public")
        op.drop_column("detections", "summary", schema="public")
