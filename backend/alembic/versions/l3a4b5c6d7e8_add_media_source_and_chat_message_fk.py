"""Add media.source, media.chat_message_id FK, and nullable media.inspection_id with backfill."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "l3a4b5c6d7e8"
down_revision: Union[str, None] = "k2f3a4b5c6d7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    is_pg = bind.dialect.name == "postgresql"
    schema = "public" if is_pg else None

    if "media" not in set(inspector.get_table_names(schema=schema)):
        return

    media_cols = {c["name"]: c for c in inspector.get_columns("media", schema=schema)}
    media_fks = {fk.get("name") for fk in inspector.get_foreign_keys("media", schema=schema)}
    media_indexes = {idx.get("name") for idx in inspector.get_indexes("media", schema=schema)}

    if is_pg:
        insp_col = media_cols.get("inspection_id")
        if insp_col and not insp_col.get("nullable", True):
            op.alter_column(
                "media",
                "inspection_id",
                existing_type=sa.Uuid(as_uuid=True),
                nullable=True,
                schema="public",
            )

        if "source" not in media_cols:
            op.add_column(
                "media",
                sa.Column(
                    "source",
                    sa.String(length=50),
                    nullable=False,
                    server_default="inspections",
                ),
                schema="public",
            )
        if "ix_media_source" not in media_indexes:
            op.create_index("ix_media_source", "media", ["source"], unique=False, schema="public")

        if "chat_message_id" not in media_cols:
            op.add_column(
                "media",
                sa.Column("chat_message_id", sa.Uuid(as_uuid=True), nullable=True),
                schema="public",
            )
        if "fk_media_chat_message_id" not in media_fks:
            op.create_foreign_key(
                "fk_media_chat_message_id",
                "media",
                "chat_messages",
                ["chat_message_id"],
                ["chat_message_id"],
                source_schema="public",
                referent_schema="public",
                ondelete="SET NULL",
            )
        if "ix_media_chat_message_id" not in media_indexes:
            op.create_index(
                "ix_media_chat_message_id",
                "media",
                ["chat_message_id"],
                unique=False,
                schema="public",
            )

        # 1. Classify existing chat vs inspection rows cleanly
        op.execute(
            sa.text("""
                UPDATE public.media
                SET source = 'chat_messages'
                WHERE COALESCE(metadata->>'source', '') IN ('intelligence_chat', 'chat_messages')
                   OR file_path LIKE 'chat/%'
            """)
        )
        # 2. Link orphaned multimodal chat_messages.attached_media_id where session/time matches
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
                     AND ABS(EXTRACT(EPOCH FROM (m.created_at - c.started_at))) <= 300
                    WHERE c.attached_media_id IS NULL
                      AND c.route = 'multimodal'
                    ORDER BY c.chat_message_id, ABS(EXTRACT(EPOCH FROM (m.created_at - c.started_at))) ASC
                ) AS match
                WHERE cm.chat_message_id = match.chat_message_id
                  AND cm.attached_media_id IS NULL
            """)
        )
        # 3. Populate media.chat_message_id FK from attached_media_id & matching session/time
        op.execute(
            sa.text("""
                UPDATE public.media m
                SET chat_message_id = cm.chat_message_id
                FROM public.chat_messages cm
                WHERE cm.attached_media_id = m.media_id
                  AND m.chat_message_id IS NULL
            """)
        )
        op.execute(
            sa.text("""
                UPDATE public.media m
                SET chat_message_id = match.chat_message_id
                FROM (
                    SELECT DISTINCT ON (m2.media_id)
                        m2.media_id,
                        c.chat_message_id
                    FROM public.media m2
                    JOIN public.chat_messages c
                      ON c.session_id::text = m2.metadata->>'chat_session_id'
                     AND c.route = 'multimodal'
                     AND ABS(EXTRACT(EPOCH FROM (m2.created_at - c.started_at))) <= 300
                    WHERE m2.source = 'chat_messages'
                      AND m2.chat_message_id IS NULL
                    ORDER BY m2.media_id, ABS(EXTRACT(EPOCH FROM (m2.created_at - c.started_at))) ASC
                ) AS match
                WHERE m.media_id = match.media_id
                  AND m.chat_message_id IS NULL
            """)
        )
        # 4. Backfill missing uploaded_by from chat_messages.user_id / chat_sessions.user_id / inspections.user_id
        op.execute(
            sa.text("""
                UPDATE public.media m
                SET uploaded_by = cm.user_id
                FROM public.chat_messages cm
                WHERE m.uploaded_by IS NULL
                  AND (m.chat_message_id = cm.chat_message_id OR cm.attached_media_id = m.media_id)
                  AND cm.user_id IS NOT NULL
            """)
        )
        op.execute(
            sa.text("""
                UPDATE public.media m
                SET uploaded_by = cs.user_id
                FROM public.chat_sessions cs
                WHERE m.uploaded_by IS NULL
                  AND m.source = 'chat_messages'
                  AND m.metadata->>'chat_session_id' = cs.id::text
                  AND cs.user_id IS NOT NULL
            """)
        )
        op.execute(
            sa.text("""
                UPDATE public.media m
                SET uploaded_by = i.user_id
                FROM public.inspections i
                WHERE m.uploaded_by IS NULL
                  AND m.inspection_id = i.inspection_id
                  AND i.user_id IS NOT NULL
            """)
        )
    else:
        with op.batch_alter_table("media") as batch_op:
            insp_col = media_cols.get("inspection_id")
            if insp_col and not insp_col.get("nullable", True):
                batch_op.alter_column(
                    "inspection_id",
                    existing_type=sa.Uuid(as_uuid=True),
                    nullable=True,
                )
            if "source" not in media_cols:
                batch_op.add_column(
                    sa.Column(
                        "source",
                        sa.String(length=50),
                        nullable=False,
                        server_default="inspections",
                    )
                )
            if "chat_message_id" not in media_cols:
                batch_op.add_column(
                    sa.Column("chat_message_id", sa.Uuid(as_uuid=True), nullable=True)
                )


def downgrade() -> None:
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"
    if is_pg:
        op.drop_index("ix_media_chat_message_id", table_name="media", schema="public")
        op.drop_constraint("fk_media_chat_message_id", "media", schema="public", type_="foreignkey")
        op.drop_column("media", "chat_message_id", schema="public")
        op.drop_index("ix_media_source", table_name="media", schema="public")
        op.drop_column("media", "source", schema="public")
