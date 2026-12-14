"""Merge chat turns and agent audit rows into chat_messages; add idle summaries."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB


revision: str = "v7d8e9f0a1b2"
down_revision: Union[str, None] = "u6c7d8e9f0a1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(bind, table: str) -> bool:
    return sa.inspect(bind).has_table(table, schema="public")


def _columns(bind, table: str) -> set[str]:
    if not _has_table(bind, table):
        return set()
    return {col["name"] for col in sa.inspect(bind).get_columns(table, schema="public")}


def _add(bind, table: str, column: sa.Column) -> None:
    if column.name not in _columns(bind, table):
        op.add_column(table, column, schema="public")


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        raise RuntimeError("Chat consolidation migration currently requires PostgreSQL/Neon.")

    # Keep chat_analysis available on new installs as well as existing Neon DBs.
    bind.execute(sa.text("""
        CREATE TABLE IF NOT EXISTS public.chat_analysis (
            serial_no SERIAL PRIMARY KEY,
            analysis_id UUID NOT NULL DEFAULT gen_random_uuid() UNIQUE,
            summary TEXT,
            risk_level VARCHAR(50),
            safety_action TEXT,
            recommanded_followups JSONB,
            created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
            session_id UUID NOT NULL,
            user_id UUID
        )
    """))

    if _has_table(bind, "chat_sessions"):
        _add(bind, "chat_sessions", sa.Column("summary", sa.Text(), nullable=True))
        _add(bind, "chat_sessions", sa.Column("summary_status", sa.String(20), nullable=False, server_default="pending"))
        _add(bind, "chat_sessions", sa.Column("summary_generated_at", sa.DateTime(timezone=True), nullable=True))
        _add(bind, "chat_sessions", sa.Column("summary_source_updated_at", sa.DateTime(timezone=True), nullable=True))
        _add(bind, "chat_sessions", sa.Column("summary_generation_started_at", sa.DateTime(timezone=True), nullable=True))
        _add(bind, "chat_sessions", sa.Column("summary_attempts", sa.Integer(), nullable=False, server_default="0"))
        _add(bind, "chat_sessions", sa.Column("summary_error", sa.Text(), nullable=True))
        bind.execute(sa.text(
            "CREATE INDEX IF NOT EXISTS ix_chat_sessions_summary_due "
            "ON public.chat_sessions (is_active, summary_status, updated_at)"
        ))

    if _has_table(bind, "chat_messages"):
        message_columns = (
            sa.Column("agent_run_id", sa.Uuid(), nullable=True),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("error", sa.Text(), nullable=True),
            sa.Column("error_code", sa.String(100), nullable=True),
            sa.Column("status", sa.String(50), nullable=True),
            sa.Column("route", sa.String(50), nullable=True),
            sa.Column("tool_name", JSONB(), nullable=True),
            sa.Column("argument", JSONB(), nullable=True),
            sa.Column("result", JSONB(), nullable=True),
            sa.Column("tool_calls", JSONB(), nullable=True),
            sa.Column("risk_score", sa.Float(), nullable=True),
            sa.Column("total_tokens", sa.Integer(), nullable=True),
            sa.Column("estimated_cost_usd", sa.Float(), nullable=True),
            sa.Column("agent_run_latency_ms", sa.Float(), nullable=True),
            sa.Column("agent_tool_calls_latency_ms", sa.Float(), nullable=True),
            sa.Column("total_latency_ms", sa.Float(), nullable=True),
            sa.Column("prompt_tokens", sa.Integer(), nullable=True),
            sa.Column("completion_tokens", sa.Integer(), nullable=True),
            sa.Column("token_source", sa.String(50), nullable=True),
            sa.Column("cost_usd", sa.Float(), nullable=True),
            sa.Column("cost_source", sa.String(50), nullable=True),
        )
        for column in message_columns:
            _add(bind, "chat_messages", column)
        cols = _columns(bind, "chat_messages")
        if "session_id" in cols:
            op.alter_column("chat_messages", "session_id", schema="public", existing_type=sa.Uuid(), nullable=True)
        bind.execute(sa.text("ALTER TABLE public.chat_messages ALTER COLUMN started_at SET DEFAULT CURRENT_TIMESTAMP"))
        bind.execute(sa.text("UPDATE public.chat_messages SET started_at = created_at WHERE started_at IS NULL"))
        bind.execute(sa.text("UPDATE public.chat_messages SET risk_score = CASE lower(risk_level) WHEN 'high' THEN 0.9 WHEN 'medium' THEN 0.5 WHEN 'low' THEN 0.1 ELSE NULL END WHERE risk_score IS NULL"))

    # Move user-specific memory into an inert JSON archive on users, then remove
    # the unused table. This keeps the existing values without feeding them back
    # into agent prompts.
    if _has_table(bind, "users"):
        _add(bind, "users", sa.Column("user_context_archive", JSONB(), nullable=True))
        if _has_table(bind, "user_memory"):
            bind.execute(sa.text("""
                UPDATE public.users u
                SET user_context_archive = COALESCE(u.user_context_archive, '{}'::jsonb) || m.entries
                FROM (
                    SELECT user_id, jsonb_object_agg(key, value ORDER BY updated_at) AS entries
                    FROM public.user_memory
                    WHERE user_id IS NOT NULL
                    GROUP BY user_id
                ) m
                WHERE u.user_id = m.user_id
            """))

    # Consolidate old agent runs with their matching chat turn. Runs without a
    # matching turn are retained as standalone chat_messages rows (session_id is
    # nullable for those legacy audit events).
    if _has_table(bind, "agent_runs") and _has_table(bind, "chat_messages"):
        calls_exists = _has_table(bind, "agent_tool_calls")
        tool_subquery = """
            SELECT jsonb_agg(jsonb_build_object(
                'id', tc.agent_tool_calls_id,
                'step_index', tc.step_index,
                'tool_name', tc.tool_name,
                'arguments', tc.arguments,
                'result', tc.result,
                'status', tc.status,
                'latency_ms', tc.latency_ms,
                'created_at', tc.created_at
            ) ORDER BY tc.step_index NULLS LAST, tc.created_at, tc.serial_no)
            FROM public.agent_tool_calls tc
            WHERE tc.agent_run_id = ar.agent_runs_id
        """ if calls_exists else "SELECT '[]'::jsonb"

        bind.execute(sa.text(f"""
            WITH candidates AS (
                SELECT cm.message_id, ar.agent_runs_id,
                       row_number() OVER (
                           PARTITION BY ar.agent_runs_id
                           ORDER BY abs(extract(epoch FROM (cm.created_at - COALESCE(ar.started_at, cm.created_at)))), cm.serial_no
                       ) AS run_rank,
                       row_number() OVER (
                           PARTITION BY cm.message_id
                           ORDER BY abs(extract(epoch FROM (cm.created_at - COALESCE(ar.started_at, cm.created_at)))), ar.agent_runs_id
                       ) AS message_rank
                FROM public.agent_runs ar
                JOIN public.chat_messages cm
                  ON cm.session_id = ar.session_id
                 AND cm.user_message IS NOT DISTINCT FROM ar.input
                WHERE ar.session_id IS NOT NULL
            ), matches AS (
                SELECT message_id, agent_runs_id
                FROM candidates WHERE run_rank = 1 AND message_rank = 1
            ), tool_data AS (
                SELECT ar.agent_runs_id, COALESCE(({tool_subquery}), '[]'::jsonb) AS calls
                FROM public.agent_runs ar
                GROUP BY ar.agent_runs_id
            )
            UPDATE public.chat_messages cm SET
                agent_run_id = ar.agent_runs_id,
                started_at = COALESCE(ar.started_at, cm.created_at),
                completed_at = ar.completed_at,
                error = ar.error,
                error_code = ar.error_code,
                status = ar.status,
                route = ar.route,
                total_tokens = ar.total_tokens,
                estimated_cost_usd = ar.estimated_cost_usd,
                agent_run_latency_ms = ar.latency_ms,
                agent_tool_calls_latency_ms = COALESCE((
                    SELECT sum((tool.value->>'latency_ms')::double precision)
                    FROM jsonb_array_elements(td.calls) AS tool(value)
                ), 0),
                total_latency_ms = ar.latency_ms,
                prompt_tokens = ar.prompt_tokens,
                completion_tokens = ar.completion_tokens,
                token_source = ar.token_source,
                cost_usd = ar.cost_usd,
                cost_source = ar.cost_source,
                tool_calls = td.calls,
                tool_name = COALESCE((SELECT jsonb_agg(tool.value->'tool_name') FROM jsonb_array_elements(td.calls) AS tool(value)), '[]'::jsonb),
                argument = COALESCE((SELECT jsonb_agg(tool.value->'arguments') FROM jsonb_array_elements(td.calls) AS tool(value)), '[]'::jsonb),
                result = COALESCE((SELECT jsonb_agg(tool.value->'result') FROM jsonb_array_elements(td.calls) AS tool(value)), '[]'::jsonb)
            FROM matches m
            JOIN public.agent_runs ar ON ar.agent_runs_id = m.agent_runs_id
            JOIN tool_data td ON td.agent_runs_id = ar.agent_runs_id
            WHERE cm.message_id = m.message_id
        """))

        bind.execute(sa.text(f"""
            INSERT INTO public.chat_messages (
                message_id, user_message, assistant_response, final_agent_reply, created_at,
                session_id, user_id, agent_run_id, started_at, completed_at, error,
                error_code, status, route, total_tokens, estimated_cost_usd,
                agent_run_latency_ms, agent_tool_calls_latency_ms, total_latency_ms,
                prompt_tokens, completion_tokens, token_source, cost_usd, cost_source,
                tool_calls, tool_name, argument, result
            )
            SELECT gen_random_uuid(), ar.input, ar.output, ar.output,
                   COALESCE(ar.started_at, CURRENT_TIMESTAMP), ar.session_id, ar.user_id,
                   ar.agent_runs_id, ar.started_at, ar.completed_at, ar.error,
                   ar.error_code, ar.status, ar.route, ar.total_tokens, ar.estimated_cost_usd,
                   ar.latency_ms, COALESCE((SELECT sum((tool.value->>'latency_ms')::double precision)
                       FROM jsonb_array_elements(COALESCE(({tool_subquery}), '[]'::jsonb)) AS tool(value)), 0),
                   ar.latency_ms, ar.prompt_tokens, ar.completion_tokens, ar.token_source,
                   ar.cost_usd, ar.cost_source,
                   COALESCE(({tool_subquery}), '[]'::jsonb),
                   COALESCE((SELECT jsonb_agg(tool.value->'tool_name') FROM jsonb_array_elements(COALESCE(({tool_subquery}), '[]'::jsonb)) AS tool(value)), '[]'::jsonb),
                   COALESCE((SELECT jsonb_agg(tool.value->'arguments') FROM jsonb_array_elements(COALESCE(({tool_subquery}), '[]'::jsonb)) AS tool(value)), '[]'::jsonb),
                   COALESCE((SELECT jsonb_agg(tool.value->'result') FROM jsonb_array_elements(COALESCE(({tool_subquery}), '[]'::jsonb)) AS tool(value)), '[]'::jsonb)
            FROM public.agent_runs ar
            WHERE NOT EXISTS (
                SELECT 1 FROM public.chat_messages cm WHERE cm.agent_run_id = ar.agent_runs_id
            )
        """))

    # This compact lookup makes ChatAnalysis one row per session. If a legacy
    # database has duplicates, the existing rows are preserved and no unique
    # constraint is imposed; application upserts update all existing rows.
    if _has_table(bind, "chat_messages"):
        bind.execute(sa.text("CREATE UNIQUE INDEX IF NOT EXISTS ix_chat_messages_agent_run_id ON public.chat_messages(agent_run_id) WHERE agent_run_id IS NOT NULL"))

    if _has_table(bind, "agent_tool_calls"):
        op.drop_table("agent_tool_calls", schema="public")
    if _has_table(bind, "agent_runs"):
        op.drop_table("agent_runs", schema="public")
    if _has_table(bind, "user_memory"):
        op.drop_table("user_memory", schema="public")

    # Read-only views keep existing audit endpoints and SQL clients compatible;
    # chat_messages is now the only physical table holding these records.
    bind.execute(sa.text("""
        CREATE VIEW public.agent_runs AS
        SELECT cm.serial_no,
               cm.agent_run_id AS agent_runs_id,
               COALESCE(cm.status, 'completed') AS status,
               cm.user_message AS input,
               cm.assistant_response AS output,
               cm.started_at,
               cm.completed_at,
               cm.error,
               cm.error_code,
               COALESCE(cm.route, 'multimodal') AS route,
               COALESCE(cm.route, 'multimodal') AS route_name,
               COALESCE(cm.total_tokens, 0) AS total_tokens,
               COALESCE(cm.estimated_cost_usd, 0.0) AS estimated_cost_usd,
               COALESCE(cm.total_latency_ms, cm.agent_run_latency_ms, 0.0) AS latency_ms,
               cm.prompt_tokens,
               cm.completion_tokens,
               cm.token_source,
               cm.cost_usd,
               cm.cost_source,
               cm.user_id,
               cm.session_id
        FROM public.chat_messages cm
        WHERE cm.agent_run_id IS NOT NULL
    """))
    bind.execute(sa.text("""
        CREATE VIEW public.agent_tool_calls AS
        SELECT row_number() OVER (ORDER BY cm.serial_no, call.ordinality)::integer AS serial_no,
               COALESCE((call.value->>'id')::uuid, gen_random_uuid()) AS agent_tool_calls_id,
               call.value->>'tool_name' AS tool_name,
               call.value->'arguments' AS arguments,
               call.value->'result' AS result,
               COALESCE(call.value->>'status', 'success') AS status,
               COALESCE((call.value->>'latency_ms')::double precision, 0.0) AS latency_ms,
               COALESCE((call.value->>'created_at')::timestamptz, cm.completed_at, cm.created_at) AS created_at,
               cm.agent_run_id,
               COALESCE((call.value->>'step_index')::integer, call.ordinality::integer) AS step_index
        FROM public.chat_messages cm
        CROSS JOIN LATERAL jsonb_array_elements(COALESCE(cm.tool_calls, '[]'::jsonb)) WITH ORDINALITY AS call(value, ordinality)
        WHERE cm.agent_run_id IS NOT NULL
    """))


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    # Recreate the retired relations from the compatibility views before dropping
    # the views. The merged chat rows remain intact, including orphan audit rows.
    bind.execute(sa.text("CREATE TABLE public.agent_runs_restore AS SELECT * FROM public.agent_runs"))
    bind.execute(sa.text("CREATE TABLE public.agent_tool_calls_restore AS SELECT * FROM public.agent_tool_calls"))
    bind.execute(sa.text("DROP VIEW public.agent_tool_calls"))
    bind.execute(sa.text("DROP VIEW public.agent_runs"))
    bind.execute(sa.text("ALTER TABLE public.agent_runs_restore RENAME TO agent_runs"))
    bind.execute(sa.text("ALTER TABLE public.agent_tool_calls_restore RENAME TO agent_tool_calls"))
    bind.execute(sa.text("ALTER TABLE public.agent_runs ADD PRIMARY KEY (serial_no)"))
    bind.execute(sa.text("CREATE UNIQUE INDEX agent_runs_restore_id_uq ON public.agent_runs(agent_runs_id)"))
    bind.execute(sa.text("ALTER TABLE public.agent_tool_calls ADD PRIMARY KEY (serial_no)"))
    bind.execute(sa.text("CREATE UNIQUE INDEX agent_tool_calls_restore_id_uq ON public.agent_tool_calls(agent_tool_calls_id)"))
    bind.execute(sa.text("ALTER TABLE public.agent_tool_calls ADD CONSTRAINT agent_tool_calls_agent_run_id_fkey FOREIGN KEY (agent_run_id) REFERENCES public.agent_runs(agent_runs_id) ON DELETE CASCADE"))

    if "user_context_archive" in _columns(bind, "users"):
        bind.execute(sa.text("""
            CREATE TABLE IF NOT EXISTS public.user_memory (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                key VARCHAR(100) NOT NULL,
                value TEXT NOT NULL,
                updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
                user_id UUID REFERENCES public.users(user_id) ON DELETE CASCADE,
                serial_no SERIAL UNIQUE
            )
        """))
        bind.execute(sa.text("""
            INSERT INTO public.user_memory (user_id, key, value)
            SELECT u.user_id, item.key, item.value
            FROM public.users u
            CROSS JOIN LATERAL jsonb_each_text(COALESCE(u.user_context_archive, '{}'::jsonb)) item
        """))
        op.drop_column("users", "user_context_archive", schema="public")
