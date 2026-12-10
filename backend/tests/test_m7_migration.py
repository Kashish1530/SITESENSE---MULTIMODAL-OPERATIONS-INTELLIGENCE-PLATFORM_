"""Isolated upgrade/downgrade test for the M7 agent metrics migration.

The repository's Alembic chain contains an earlier revision that cannot run on
SQLite (``create_foreign_key`` is unsupported). This test therefore exercises
the M7 revision directly against a minimal SQLite schema, which is exactly what
the SQLite-based backend test suite uses.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

MIGRATION_PATH = (
    Path(__file__).resolve().parents[1]
    / "alembic"
    / "versions"
    / "d4f1a2b3c456_m7_agent_execution_metrics.py"
)


def _load_migration():
    spec = importlib.util.spec_from_file_location("m7_migration", MIGRATION_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _run(engine, migration, direction: str) -> None:
    with engine.begin() as connection:
        context = MigrationContext.configure(connection)
        with Operations.context(context):
            getattr(migration, direction)()


def _columns(engine, table: str) -> set:
    return {column["name"] for column in sa.inspect(engine).get_columns(table)}


def _indexes(engine, table: str) -> set:
    return {index["name"] for index in sa.inspect(engine).get_indexes(table)}


def _make_engine():
    engine = sa.create_engine("sqlite:///:memory:")
    metadata = sa.MetaData()
    sa.Table(
        "agent_runs",
        metadata,
        sa.Column("agent_runs_id", sa.String(36), primary_key=True),
        # Pre-existing shared columns: the migration must not duplicate or drop them.
        sa.Column("route", sa.String(50), nullable=True),
        sa.Column("total_tokens", sa.Integer(), nullable=True),
        sa.Column("latency_ms", sa.Float(), nullable=True),
    )
    sa.Table(
        "agent_tool_calls",
        metadata,
        sa.Column("agent_tool_calls_id", sa.String(36), primary_key=True),
        sa.Column("agent_run_id", sa.String(36), nullable=False),
        sa.Column("latency_ms", sa.Float(), nullable=True),
    )
    metadata.create_all(engine)
    return engine


def test_m7_migration_upgrades_and_downgrades_without_destroying_shared_columns():
    migration = _load_migration()
    engine = _make_engine()

    _run(engine, migration, "upgrade")
    run_columns = _columns(engine, "agent_runs")
    call_columns = _columns(engine, "agent_tool_calls")
    assert {"route", "total_tokens", "latency_ms"} <= run_columns
    assert {"token_source", "cost_usd", "cost_source", "error_code", "prompt_tokens", "completion_tokens"} <= run_columns
    assert {"latency_ms", "step_index"} <= call_columns
    assert "ix_agent_runs_route" in _indexes(engine, "agent_runs")
    assert "ix_agent_runs_latency_ms" in _indexes(engine, "agent_runs")
    assert "ix_agent_tool_calls_run_step" in _indexes(engine, "agent_tool_calls")

    _run(engine, migration, "downgrade")
    run_columns = _columns(engine, "agent_runs")
    call_columns = _columns(engine, "agent_tool_calls")
    # M7-owned columns are removed...
    assert not {"token_source", "cost_usd", "cost_source", "error_code"} & run_columns
    assert "step_index" not in call_columns
    # ...but shared/pre-existing columns are preserved.
    assert {"route", "total_tokens", "latency_ms"} <= run_columns
    assert "latency_ms" in call_columns
    assert "ix_agent_runs_route" not in _indexes(engine, "agent_runs")

    # Re-running upgrade proves the guards are idempotent across invocations.
    _run(engine, migration, "upgrade")
    assert "token_source" in _columns(engine, "agent_runs")
    assert "step_index" in _columns(engine, "agent_tool_calls")
