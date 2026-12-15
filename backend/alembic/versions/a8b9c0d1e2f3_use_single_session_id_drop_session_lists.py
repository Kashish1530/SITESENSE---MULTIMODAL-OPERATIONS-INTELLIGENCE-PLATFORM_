"""Replace session_ids and session_titles with single session_id FK on chat_analysis."""

import uuid
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "a8b9c0d1e2f3"
down_revision: Union[str, None] = "z7a8b9c0d1e2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    is_pg = bind.dialect.name == "postgresql"
    schema = "public" if is_pg else None
    cols = {c["name"] for c in inspector.get_columns("chat_analysis", schema=schema)}

    if "session_id" not in cols:
        op.add_column(
            "chat_analysis",
            sa.Column("session_id", sa.Uuid(), nullable=True),
            schema=schema,
        )
        op.create_foreign_key(
            "chat_analysis_session_id_fkey",
            "chat_analysis",
            "chat_sessions",
            ["session_id"],
            ["id"],
            source_schema=schema,
            referent_schema=schema,
            ondelete="SET NULL",
        )
        op.create_index(
            "ix_chat_analysis_session_id",
            "chat_analysis",
            ["session_id"],
            schema=schema,
        )

    # Migrate last session UUID from session_ids (when present) before dropping session_ids
    if "session_ids" in cols:
        table_ref = "public.chat_analysis" if is_pg else "chat_analysis"
        rows = bind.execute(
            sa.text(f"SELECT analysis_id, session_ids FROM {table_ref}")
        ).fetchall()
        for aid, sids in rows:
            if isinstance(sids, list) and sids:
                try:
                    last_sid = uuid.UUID(str(sids[-1]))
                except Exception:
                    last_sid = None
                if last_sid is not None:
                    bind.execute(
                        sa.text(
                            f"UPDATE {table_ref} SET session_id = :sid WHERE analysis_id = :aid"
                        ),
                        {"sid": last_sid, "aid": aid},
                    )
        op.drop_column("chat_analysis", "session_ids", schema=schema)

    if "session_titles" in cols:
        op.drop_column("chat_analysis", "session_titles", schema=schema)


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    is_pg = bind.dialect.name == "postgresql"
    schema = "public" if is_pg else None
    cols = {c["name"] for c in inspector.get_columns("chat_analysis", schema=schema)}
    json_type = postgresql.JSONB(astext_type=sa.Text()) if is_pg else sa.JSON()

    if "session_ids" not in cols:
        op.add_column("chat_analysis", sa.Column("session_ids", json_type, nullable=True), schema=schema)
    if "session_titles" not in cols:
        op.add_column(
            "chat_analysis",
            sa.Column(
                "session_titles",
                json_type,
                server_default=sa.text("'[]'::jsonb") if is_pg else None,
                nullable=False,
            ),
            schema=schema,
        )
    if "session_id" in cols:
        fks = {fk["name"] for fk in inspector.get_foreign_keys("chat_analysis", schema=schema)}
        if "chat_analysis_session_id_fkey" in fks:
            op.drop_constraint("chat_analysis_session_id_fkey", "chat_analysis", schema=schema, type_="foreignkey")
        idxs = {idx["name"] for idx in inspector.get_indexes("chat_analysis", schema=schema)}
        if "ix_chat_analysis_session_id" in idxs:
            op.drop_index("ix_chat_analysis_session_id", table_name="chat_analysis", schema=schema)
        op.drop_column("chat_analysis", "session_id", schema=schema)
