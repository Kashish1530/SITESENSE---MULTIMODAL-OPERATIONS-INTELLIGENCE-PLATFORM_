"""Refactor chat_analysis to dedicated context columns and rich user_facts JSON."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql


revision: str = "z7a8b9c0d1e2"
down_revision: Union[str, None] = "y6z7a8b9c0d1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    is_pg = bind.dialect.name == "postgresql"
    schema = "public" if is_pg else None
    cols = {c["name"] for c in inspector.get_columns("chat_analysis", schema=schema)}
    json_type = postgresql.JSONB(astext_type=sa.Text()) if is_pg else sa.JSON()

    for drop_col in (
        "embedding",
        "period_start",
        "period_end",
        "summary_method",
        "model_name",
        "prompt_version",
        "memory_facts",
    ):
        if drop_col in cols:
            op.drop_column("chat_analysis", drop_col, schema=schema)

    for arr_col in ("sites", "hazard_classes", "unresolved_topics", "session_titles"):
        if arr_col not in cols:
            op.add_column(
                "chat_analysis",
                sa.Column(
                    arr_col,
                    json_type,
                    server_default=sa.text("'[]'::jsonb") if is_pg else None,
                    nullable=False,
                ),
                schema=schema,
            )

    if "user_facts" not in cols:
        op.add_column(
            "chat_analysis",
            sa.Column(
                "user_facts",
                json_type,
                server_default=sa.text("'{}'::jsonb") if is_pg else None,
                nullable=False,
            ),
            schema=schema,
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    is_pg = bind.dialect.name == "postgresql"
    schema = "public" if is_pg else None
    cols = {c["name"] for c in inspector.get_columns("chat_analysis", schema=schema)}
    json_type = postgresql.JSONB(astext_type=sa.Text()) if is_pg else sa.JSON()

    for col in ("user_facts", "session_titles", "unresolved_topics", "hazard_classes", "sites"):
        if col in cols:
            op.drop_column("chat_analysis", col, schema=schema)

    if "memory_facts" not in cols:
        op.add_column(
            "chat_analysis",
            sa.Column("memory_facts", json_type, server_default=sa.text("'{}'::jsonb") if is_pg else None, nullable=False),
            schema=schema,
        )
    if "embedding" not in cols:
        op.add_column(
            "chat_analysis",
            sa.Column("embedding", Vector(384) if is_pg else sa.JSON(), nullable=True),
            schema=schema,
        )
    if "period_start" not in cols:
        op.add_column(
            "chat_analysis",
            sa.Column("period_start", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
            schema=schema,
        )
    if "period_end" not in cols:
        op.add_column(
            "chat_analysis",
            sa.Column("period_end", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
            schema=schema,
        )
    if "summary_method" not in cols:
        op.add_column(
            "chat_analysis",
            sa.Column("summary_method", sa.String(length=32), server_default="llm", nullable=False),
            schema=schema,
        )
    if "model_name" not in cols:
        op.add_column(
            "chat_analysis",
            sa.Column("model_name", sa.String(length=100), server_default="toon_extractive", nullable=False),
            schema=schema,
        )
    if "prompt_version" not in cols:
        op.add_column(
            "chat_analysis",
            sa.Column("prompt_version", sa.String(length=32), server_default="v2-plain-text", nullable=False),
            schema=schema,
        )
