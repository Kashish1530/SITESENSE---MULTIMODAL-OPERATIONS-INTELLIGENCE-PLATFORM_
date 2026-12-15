"""Enrich chat_analysis with AI memory, tenant scope, temporal window, and lineage columns."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql


revision: str = "y6z7a8b9c0d1"
down_revision: Union[str, None] = "x5y6z7a8b9c0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    is_pg = bind.dialect.name == "postgresql"
    schema = "public" if is_pg else None
    cols = {c["name"] for c in inspector.get_columns("chat_analysis", schema=schema)}
    json_type = postgresql.JSONB(astext_type=sa.Text()) if is_pg else sa.JSON()

    if "company_id" not in cols:
        op.add_column(
            "chat_analysis",
            sa.Column("company_id", sa.Uuid(), nullable=True),
            schema=schema,
        )
        op.create_foreign_key(
            "chat_analysis_company_id_fkey",
            "chat_analysis",
            "companies",
            ["company_id"],
            ["company_id"],
            source_schema=schema,
            referent_schema=schema,
            ondelete="SET NULL",
        )
        op.create_index(
            "ix_chat_analysis_company_id",
            "chat_analysis",
            ["company_id"],
            schema=schema,
        )

    if "site_ids" not in cols:
        op.add_column(
            "chat_analysis",
            sa.Column("site_ids", json_type, server_default=sa.text("'[]'::jsonb") if is_pg else None, nullable=False),
            schema=schema,
        )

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


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    is_pg = bind.dialect.name == "postgresql"
    schema = "public" if is_pg else None
    cols = {c["name"] for c in inspector.get_columns("chat_analysis", schema=schema)}

    if "company_id" in cols:
        fks = {fk["name"] for fk in inspector.get_foreign_keys("chat_analysis", schema=schema)}
        if "chat_analysis_company_id_fkey" in fks:
            op.drop_constraint("chat_analysis_company_id_fkey", "chat_analysis", schema=schema, type_="foreignkey")
        idxs = {idx["name"] for idx in inspector.get_indexes("chat_analysis", schema=schema)}
        if "ix_chat_analysis_company_id" in idxs:
            op.drop_index("ix_chat_analysis_company_id", table_name="chat_analysis", schema=schema)
        op.drop_column("chat_analysis", "company_id", schema=schema)

    for col in (
        "prompt_version",
        "model_name",
        "summary_method",
        "period_end",
        "period_start",
        "embedding",
        "memory_facts",
        "site_ids",
    ):
        if col in cols:
            op.drop_column("chat_analysis", col, schema=schema)
