"""m7 agent execution metrics and trace ordering

Revision ID: d4f1a2b3c456
Revises: c3e8a7f1b529
Create Date: 2026-12-08

Additive, guarded migration for M7.2 / M7.3.

Important context
-----------------
There are three historical descriptions of the agent tables in this
repository and they do not agree:

* the SQLAlchemy models in ``backend/app/models/agent_review.py``,
* the baseline Alembic revision (which already declares ``route``,
  ``total_tokens``, ``prompt_tokens``, ``completion_tokens``, ``latency_ms``),
* the production Neon schema described by
  ``legacy/database_sql/strict_neon_schema_v6.py`` (which does not).

Because the real Neon schema could not be inspected while this migration was
written, every column is added only when the inspector reports it missing. The
downgrade deliberately drops only the columns introduced by M7 and leaves
shared columns (``route``, ``total_tokens``, ...) intact, since they may have
predated this revision. This keeps the migration safe and non-destructive; it
is not a full schema reset.
"""

from typing import Dict, Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "d4f1a2b3c456"
down_revision: Union[str, None] = "c3e8a7f1b529"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _agent_run_columns() -> Dict[str, sa.Column]:
    """Fresh Column objects per invocation (Columns are not safely reusable)."""
    return {
        "route": sa.Column("route", sa.String(length=50), nullable=True),
        "total_tokens": sa.Column("total_tokens", sa.Integer(), nullable=True),
        "prompt_tokens": sa.Column("prompt_tokens", sa.Integer(), nullable=True),
        "completion_tokens": sa.Column("completion_tokens", sa.Integer(), nullable=True),
        "token_source": sa.Column("token_source", sa.String(length=20), nullable=True),
        "cost_usd": sa.Column("cost_usd", sa.Float(), nullable=True),
        "cost_source": sa.Column("cost_source", sa.String(length=20), nullable=True),
        "latency_ms": sa.Column("latency_ms", sa.Float(), nullable=True),
        "error_code": sa.Column("error_code", sa.String(length=50), nullable=True),
    }


def _agent_tool_call_columns() -> Dict[str, sa.Column]:
    return {
        "step_index": sa.Column("step_index", sa.Integer(), nullable=True),
        "latency_ms": sa.Column("latency_ms", sa.Float(), nullable=True),
    }

# Columns this revision owns. Downgrade removes exactly these.
_M7_OWNED_AGENT_RUN_COLUMNS = ("token_source", "cost_usd", "cost_source", "error_code")
_M7_OWNED_TOOL_CALL_COLUMNS = ("step_index",)

_INDEXES = (
    ("ix_agent_runs_route", "agent_runs", ["route"], False),
    ("ix_agent_runs_latency_ms", "agent_runs", ["latency_ms"], False),
    (
        "ix_agent_tool_calls_run_step",
        "agent_tool_calls",
        ["agent_run_id", "step_index"],
        False,
    ),
)


def _existing_columns(table: str) -> set:
    inspector = sa.inspect(op.get_bind())
    if table not in inspector.get_table_names():
        return set()
    return {column["name"] for column in inspector.get_columns(table)}


def _existing_indexes(table: str) -> set:
    inspector = sa.inspect(op.get_bind())
    if table not in inspector.get_table_names():
        return set()
    return {index["name"] for index in inspector.get_indexes(table)}


def upgrade() -> None:
    existing_runs = _existing_columns("agent_runs")
    for name, column in _agent_run_columns().items():
        if name not in existing_runs:
            op.add_column("agent_runs", column)

    existing_calls = _existing_columns("agent_tool_calls")
    for name, column in _agent_tool_call_columns().items():
        if name not in existing_calls:
            op.add_column("agent_tool_calls", column)

    for index_name, table, columns, unique in _INDEXES:
        available = _existing_columns(table)
        if not all(column in available for column in columns):
            continue
        if index_name not in _existing_indexes(table):
            op.create_index(index_name, table, columns, unique=unique)


def downgrade() -> None:
    for index_name, table, _columns, _unique in _INDEXES:
        if index_name in _existing_indexes(table):
            op.drop_index(index_name, table_name=table)

    existing_runs = _existing_columns("agent_runs")
    for name in _M7_OWNED_AGENT_RUN_COLUMNS:
        if name in existing_runs:
            op.drop_column("agent_runs", name)

    existing_calls = _existing_columns("agent_tool_calls")
    for name in _M7_OWNED_TOOL_CALL_COLUMNS:
        if name in existing_calls:
            op.drop_column("agent_tool_calls", name)
