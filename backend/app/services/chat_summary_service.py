"""Generate and persist summaries for chat sessions idle for 15 minutes."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Dict, List, Sequence, Tuple
import uuid

from sqlalchemy import text

from app.config.settings import get_settings
from app.db.session import engine

logger = logging.getLogger("app.chat_summary")
IDLE_MINUTES = 15
CLAIM_LEASE_MINUTES = 10
SUMMARY_BATCH_SIZE = 10
CHUNK_CHAR_LIMIT = 12000


class ChatSummaryService:
    """Claim idle sessions, summarize their full turn history, and update chat tables."""

    @classmethod
    def process_idle_sessions(cls, batch_size: int = SUMMARY_BATCH_SIZE) -> int:
        if engine.dialect.name != "postgresql":
            return 0
        claimed: List[Tuple[uuid.UUID, datetime]] = []
        with engine.begin() as conn:
            rows = conn.execute(
                text("""
                    SELECT id, updated_at
                    FROM public.chat_sessions
                    WHERE is_active = true
                      AND EXISTS (
                          SELECT 1 FROM public.chat_messages cm
                          WHERE cm.session_id = chat_sessions.id
                      )
                      AND updated_at <= CURRENT_TIMESTAMP - (:idle_minutes * INTERVAL '1 minute')
                      AND (summary_source_updated_at IS NULL OR summary_source_updated_at < updated_at)
                      AND (
                          summary_status IN ('pending', 'failed')
                          OR (summary_status = 'generating' AND
                              summary_generation_started_at < CURRENT_TIMESTAMP - (:lease_minutes * INTERVAL '1 minute'))
                      )
                    ORDER BY updated_at ASC
                    LIMIT :batch_size
                    FOR UPDATE SKIP LOCKED
                """),
                {
                    "idle_minutes": IDLE_MINUTES,
                    "lease_minutes": CLAIM_LEASE_MINUTES,
                    "batch_size": batch_size,
                },
            ).all()
            for session_id, source_updated_at in rows:
                conn.execute(
                    text("""
                        UPDATE public.chat_sessions
                        SET summary_status = 'generating',
                            summary_generation_started_at = CURRENT_TIMESTAMP,
                            summary_attempts = summary_attempts + 1,
                            summary_error = NULL
                        WHERE id = :session_id
                    """),
                    {"session_id": session_id},
                )
                claimed.append((session_id, source_updated_at))

        processed = 0
        for session_id, source_updated_at in claimed:
            try:
                turns = cls._load_turns(session_id)
                if not turns:
                    summary = "No chat messages were recorded for this session."
                else:
                    summary = cls._summarize(turns)
                cls._save_summary(session_id, source_updated_at, summary)
                processed += 1
            except Exception as exc:
                logger.exception("Unable to summarize idle chat session %s", session_id)
                with engine.begin() as conn:
                    conn.execute(
                        text("""
                            UPDATE public.chat_sessions
                            SET summary_status = 'failed',
                                summary_generation_started_at = NULL,
                                summary_error = :error
                            WHERE id = :session_id
                              AND summary_status = 'generating'
                              AND updated_at = :source_updated_at
                        """),
                        {
                            "session_id": session_id,
                            "source_updated_at": source_updated_at,
                            "error": str(exc)[:1000],
                        },
                    )
        return processed

    @staticmethod
    def _load_turns(session_id: uuid.UUID) -> List[Dict[str, Any]]:
        with engine.connect() as conn:
            rows = conn.execute(
                text("""
                    SELECT user_message, assistant_response, started_at, attached_media_id,
                           route, intent_label, risk_level, safety_action, citations
                    FROM public.chat_messages
                    WHERE session_id = :session_id
                    ORDER BY started_at ASC, serial_no ASC
                """),
                {"session_id": session_id},
            ).mappings().all()
        return [dict(row) for row in rows]

    @classmethod
    def _summarize(cls, turns: Sequence[Dict[str, Any]]) -> str:
        settings = get_settings()
        api_key = settings.GROQ_API_KEY
        if not api_key:
            lines = ["Session overview (extractive; no summary model is configured):"]
            for idx, turn in enumerate(turns, start=1):
                question = " ".join(str(turn.get("user_message") or "").split())
                answer = " ".join(str(turn.get("assistant_response") or "").split())
                line = f"{idx}. User: {question}"
                if answer:
                    line += f" | Assistant: {answer}"
                if turn.get("attached_media_id"):
                    line += f" | Attachment: {turn['attached_media_id']}"
                lines.append(line)
            return "\n".join(lines)

        from groq import Groq

        transcript = []
        for turn in turns:
            transcript.append(
                f"User: {turn.get('user_message') or ''}\n"
                f"Assistant: {turn.get('assistant_response') or ''}"
                + (f"\nRoute: {turn['route']}" if turn.get("route") else "")
                + (f"\nRisk: {turn['risk_level']}" if turn.get("risk_level") else "")
                + (f"\nSafety action: {turn['safety_action']}" if turn.get("safety_action") else "")
                + (f"\nAttachment: {turn['attached_media_id']}" if turn.get("attached_media_id") else "")
            )
        chunks: List[str] = []
        current = ""
        for item in transcript:
            if current and len(current) + len(item) + 2 > CHUNK_CHAR_LIMIT:
                chunks.append(current)
                current = ""
            current = f"{current}\n\n{item}" if current else item
        if current:
            chunks.append(current)

        client = Groq(api_key=api_key, timeout=45, max_retries=1)
        model = settings.AGENT_MODEL or settings.GROQ_MODEL

        def summarize_block(block: str, *, final: bool = False) -> str:
            task = (
                "Combine the following chronological session notes into one complete summary."
                if final
                else "Summarize every substantive point in this chronological chat segment."
            )
            response = client.chat.completions.create(
                model=model,
                temperature=0.2,
                max_tokens=900 if final else 650,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "Write a factual SiteSense conversation summary. Preserve user goals, sites, "
                            "findings, decisions, policy citations, unresolved questions, safety risks, "
                            "and follow-up actions. Do not invent facts. Use concise headings."
                        ),
                    },
                    {"role": "user", "content": f"{task}\n\n{block}"},
                ],
            )
            return (response.choices[0].message.content or "").strip()

        block_summaries = [summarize_block(block) for block in chunks]
        if len(block_summaries) == 1:
            return block_summaries[0]
        return summarize_block("\n\n".join(block_summaries), final=True)

    @staticmethod
    def _save_summary(session_id: uuid.UUID, source_updated_at: datetime, summary: str) -> None:
        with engine.begin() as conn:
            session_row = conn.execute(
                text("""
                    UPDATE public.chat_sessions
                    SET summary = :summary,
                        summary_status = 'completed',
                        summary_generated_at = CURRENT_TIMESTAMP,
                        summary_source_updated_at = :source_updated_at,
                        summary_generation_started_at = NULL,
                        summary_error = NULL
                    WHERE id = :session_id
                      AND summary_status = 'generating'
                      AND updated_at = :source_updated_at
                    RETURNING user_id, title
                """),
                {
                    "session_id": session_id,
                    "source_updated_at": source_updated_at,
                    "summary": summary,
                },
            ).first()
            if session_row is None:
                # New activity arrived while the summary model was running.
                conn.execute(
                    text("""
                        UPDATE public.chat_sessions
                        SET summary_status = 'pending', summary_generation_started_at = NULL
                        WHERE id = :session_id AND summary_status = 'generating'
                    """),
                    {"session_id": session_id},
                )
                return

            risk = conn.execute(
                text("""
                    SELECT risk_level, safety_action
                    FROM public.chat_messages
                    WHERE session_id = :session_id
                    ORDER BY started_at DESC, serial_no DESC
                    LIMIT 1
                """),
                {"session_id": session_id},
            ).first()
            params = {
                "session_id": session_id,
                "user_id": session_row.user_id,
                "summary": summary,
                "risk_level": risk[0] if risk else None,
                "safety_action": risk[1] if risk else None,
                "followups": '{"summary_generated": true}',
            }
            conn.execute(
                text("SELECT pg_advisory_xact_lock(hashtext(CAST(:session_id AS text))::bigint)"),
                {"session_id": session_id},
            )
            updated = conn.execute(
                text("""
                    UPDATE public.chat_analysis
                    SET user_id = :user_id, summary = :summary, risk_level = :risk_level,
                        safety_action = :safety_action,
                        recommanded_followups = CAST(:followups AS jsonb),
                        updated_at = CURRENT_TIMESTAMP
                    WHERE session_id = :session_id
                """), params,
            )
            if not updated.rowcount:
                conn.execute(
                    text("""
                        INSERT INTO public.chat_analysis
                            (session_id, user_id, summary, risk_level, safety_action, recommanded_followups)
                        VALUES (:session_id, :user_id, :summary, :risk_level, :safety_action,
                                CAST(:followups AS jsonb))
                    """), params,
                )
