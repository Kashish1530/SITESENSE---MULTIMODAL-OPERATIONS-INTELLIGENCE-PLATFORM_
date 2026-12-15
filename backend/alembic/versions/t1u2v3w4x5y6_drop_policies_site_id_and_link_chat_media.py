"""Drop unused policies.site_id and link chat_messages.attached_media_id <-> media.chat_message_id."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "t1u2v3w4x5y6"
down_revision: Union[str, None] = "s0t1u2v3w4x5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    is_pg = bind.dialect.name == "postgresql"
    schema = "public" if is_pg else None

    tables = set(inspector.get_table_names(schema=schema))

    # 1. Remove leftover unused site_id column from policies (policies are company-scoped via company_id)
    if "policies" in tables:
        pol_cols = {c["name"] for c in inspector.get_columns("policies", schema=schema)}
        if "site_id" in pol_cols:
            if is_pg:
                for fk in inspector.get_foreign_keys("policies", schema="public"):
                    if "site_id" in (fk.get("constrained_columns") or []):
                        fk_name = (fk.get("name") or "").replace('"', '""')
                        if fk_name:
                            op.execute(sa.text(f'ALTER TABLE public.policies DROP CONSTRAINT IF EXISTS "{fk_name}"'))
                for idx in inspector.get_indexes("policies", schema="public"):
                    if "site_id" in (idx.get("column_names") or []):
                        idx_name = (idx.get("name") or "").replace('"', '""')
                        if idx_name:
                            op.execute(sa.text(f'DROP INDEX IF EXISTS public."{idx_name}"'))
                op.execute(sa.text("ALTER TABLE public.policies DROP COLUMN IF EXISTS site_id"))
            else:
                with op.batch_alter_table("policies") as batch_op:
                    batch_op.drop_column("site_id")

    # 2. Bidirectional backfill for chat_messages.attached_media_id <-> media.chat_message_id -> detections.message_id
    if is_pg and {"chat_messages", "media"}.issubset(tables):
        # Link media -> chat_messages first where media.chat_message_id is already known
        op.execute(
            sa.text("""
                UPDATE public.chat_messages cm
                SET attached_media_id = m.media_id
                FROM public.media m
                WHERE m.chat_message_id = cm.chat_message_id
                  AND cm.attached_media_id IS NULL
            """)
        )
        # Match unlinked multimodal chat turns to the closest chat media in the same session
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
                      ON (
                          m.metadata->>'chat_session_id' = c.session_id::text
                          OR m.file_path LIKE ('chat/' || c.session_id::text || '/%')
                      )
                     AND ABS(EXTRACT(EPOCH FROM (m.created_at - c.started_at))) <= 600
                     AND (m.chat_message_id IS NULL OR m.chat_message_id = c.chat_message_id)
                    WHERE c.attached_media_id IS NULL
                      AND c.route = 'multimodal'
                    ORDER BY c.chat_message_id,
                             ABS(EXTRACT(EPOCH FROM (m.created_at - c.started_at))) ASC,
                             m.created_at ASC
                ) AS match
                WHERE cm.chat_message_id = match.chat_message_id
                  AND cm.attached_media_id IS NULL
            """)
        )
        # Sync media.chat_message_id, media.source, and media.uploaded_by back from linked chat_messages
        op.execute(
            sa.text("""
                UPDATE public.media m
                SET chat_message_id = cm.chat_message_id,
                    source = CASE
                        WHEN m.source IN ('inspections', 'intelligence_chat')
                             AND (
                                 m.file_path LIKE 'chat/%'
                                 OR COALESCE(m.metadata->>'source', '') IN ('chat_messages', 'intelligence_chat')
                             )
                        THEN 'chat_messages'
                        ELSE m.source
                    END,
                    uploaded_by = COALESCE(m.uploaded_by, cm.user_id)
                FROM public.chat_messages cm
                WHERE cm.attached_media_id = m.media_id
                  AND (
                      m.chat_message_id IS NULL
                      OR m.uploaded_by IS NULL
                      OR m.source = 'intelligence_chat'
                      OR (
                          m.source = 'inspections'
                          AND (
                              m.file_path LIKE 'chat/%'
                              OR COALESCE(m.metadata->>'source', '') IN ('chat_messages', 'intelligence_chat')
                          )
                      )
                  )
            """)
        )
        if "detections" in tables:
            op.execute(
                sa.text("""
                    UPDATE public.detections d
                    SET message_id = m.chat_message_id,
                        user_id = COALESCE(d.user_id, m.uploaded_by)
                    FROM public.media m
                    WHERE d.media_id = m.media_id
                      AND m.chat_message_id IS NOT NULL
                      AND (d.message_id IS NULL OR d.user_id IS NULL)
                """)
            )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    is_pg = bind.dialect.name == "postgresql"
    schema = "public" if is_pg else None
    if "policies" in set(inspector.get_table_names(schema=schema)):
        pol_cols = {c["name"] for c in inspector.get_columns("policies", schema=schema)}
        if "site_id" not in pol_cols:
            op.add_column("policies", sa.Column("site_id", sa.Uuid(), nullable=True), schema=schema)
