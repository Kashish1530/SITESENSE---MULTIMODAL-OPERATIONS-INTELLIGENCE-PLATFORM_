"""Drop the retired agent audit compatibility views."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "x9a1b2c3d4e5"
down_revision: Union[str, None] = "w8f0a1b2c3d4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    bind.execute(sa.text("DROP VIEW IF EXISTS public.agent_tool_calls"))
    bind.execute(sa.text("DROP VIEW IF EXISTS public.agent_runs"))


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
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
        CROSS JOIN LATERAL jsonb_array_elements(COALESCE(cm.tool_calls, '[]'::jsonb))
            WITH ORDINALITY AS call(value, ordinality)
        WHERE cm.agent_run_id IS NOT NULL
    """))
