"""Replace site_ids and sites JSON columns with single site_id FK to sites."""

import uuid
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "c0d1e2f3a4b5"
down_revision: Union[str, None] = "b9c0d1e2f3a4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    is_pg = bind.dialect.name == "postgresql"
    schema = "public" if is_pg else None
    cols = {c["name"] for c in inspector.get_columns("chat_analysis", schema=schema)}

    if "site_id" not in cols:
        op.add_column(
            "chat_analysis",
            sa.Column("site_id", sa.Uuid(), nullable=True),
            schema=schema,
        )
        op.create_foreign_key(
            "chat_analysis_site_id_fkey",
            "chat_analysis",
            "sites",
            ["site_id"],
            ["site_id"],
            source_schema=schema,
            referent_schema=schema,
            ondelete="SET NULL",
        )
        op.create_index(
            "ix_chat_analysis_site_id",
            "chat_analysis",
            ["site_id"],
            schema=schema,
        )

    if "site_ids" in cols:
        table_ref = "public.chat_analysis" if is_pg else "chat_analysis"
        rows = bind.execute(
            sa.text(f"SELECT analysis_id, site_ids FROM {table_ref}")
        ).fetchall()
        for aid, sids in rows:
            if isinstance(sids, list) and sids:
                try:
                    primary_sid = uuid.UUID(str(sids[0]))
                except Exception:
                    primary_sid = None
                if primary_sid is not None:
                    bind.execute(
                        sa.text(
                            f"UPDATE {table_ref} SET site_id = :sid WHERE analysis_id = :aid"
                        ),
                        {"sid": primary_sid, "aid": aid},
                    )
        op.drop_column("chat_analysis", "site_ids", schema=schema)

    if "sites" in cols:
        op.drop_column("chat_analysis", "sites", schema=schema)


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    is_pg = bind.dialect.name == "postgresql"
    schema = "public" if is_pg else None
    cols = {c["name"] for c in inspector.get_columns("chat_analysis", schema=schema)}
    json_type = postgresql.JSONB(astext_type=sa.Text()) if is_pg else sa.JSON()

    if "site_ids" not in cols:
        op.add_column(
            "chat_analysis",
            sa.Column(
                "site_ids",
                json_type,
                server_default=sa.text("'[]'::jsonb") if is_pg else None,
                nullable=False,
            ),
            schema=schema,
        )
    if "sites" not in cols:
        op.add_column(
            "chat_analysis",
            sa.Column(
                "sites",
                json_type,
                server_default=sa.text("'[]'::jsonb") if is_pg else None,
                nullable=False,
            ),
            schema=schema,
        )
    if "site_id" in cols:
        fks = {fk["name"] for fk in inspector.get_foreign_keys("chat_analysis", schema=schema)}
        if "chat_analysis_site_id_fkey" in fks:
            op.drop_constraint(
                "chat_analysis_site_id_fkey",
                "chat_analysis",
                schema=schema,
                type_="foreignkey",
            )
        idxs = {idx["name"] for idx in inspector.get_indexes("chat_analysis", schema=schema)}
        if "ix_chat_analysis_site_id" in idxs:
            op.drop_index(
                "ix_chat_analysis_site_id",
                table_name="chat_analysis",
                schema=schema,
            )
        op.drop_column("chat_analysis", "site_id", schema=schema)
