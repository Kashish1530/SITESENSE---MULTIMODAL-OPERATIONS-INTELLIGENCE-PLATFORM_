"""Add sequential serial numbers to remaining public tables."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "s4a5b6c7d8e9"
down_revision: Union[str, None] = "r3f4a5b6c7d8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _quote(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    for table in inspector.get_table_names(schema="public"):
        columns = {column["name"] for column in inspector.get_columns(table, schema="public")}
        if "serial_no" in columns:
            continue

        primary_key = inspector.get_pk_constraint(table, schema="public").get("constrained_columns") or []
        if not primary_key:
            raise RuntimeError(f"Cannot add deterministic serial_no to {table}: no primary key")

        table_q = f'"public".{_quote(table)}'
        sequence = f"{table}_serial_no_seq"
        sequence_q = f'"public".{_quote(sequence)}'
        order_by = ", ".join(_quote(column) for column in primary_key)

        bind.execute(sa.text(f"CREATE SEQUENCE IF NOT EXISTS {sequence_q}"))
        bind.execute(sa.text(f"ALTER TABLE {table_q} ADD COLUMN serial_no INTEGER"))
        bind.execute(
            sa.text(
                f"""
                WITH ranked AS (
                    SELECT ctid, row_number() OVER (ORDER BY {order_by})::integer AS rn
                    FROM {table_q}
                )
                UPDATE {table_q} AS target
                SET serial_no = ranked.rn
                FROM ranked
                WHERE target.ctid = ranked.ctid
                """
            )
        )
        bind.execute(sa.text(f"ALTER TABLE {table_q} ALTER COLUMN serial_no SET NOT NULL"))
        bind.execute(
            sa.text(
                f"ALTER TABLE {table_q} ALTER COLUMN serial_no SET DEFAULT nextval('{sequence_q}'::regclass)"
            )
        )
        bind.execute(sa.text(f"ALTER SEQUENCE {sequence_q} OWNED BY {table_q}.serial_no"))
        bind.execute(
            sa.text(
                f"SELECT setval('{sequence_q}'::regclass, COALESCE((SELECT MAX(serial_no) FROM {table_q}), 1), "
                f"EXISTS (SELECT 1 FROM {table_q}))"
            )
        )


def downgrade() -> None:
    # The migration is intentionally irreversible because serial numbers are
    # presentation identifiers and callers may begin depending on them.
    pass
