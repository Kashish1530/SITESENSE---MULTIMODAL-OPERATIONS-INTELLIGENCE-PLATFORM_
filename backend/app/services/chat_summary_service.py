"""Generate and persist TOON idle session summaries and 5-session user long-term summaries."""

from __future__ import annotations

import logging
import os
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union
import uuid

from sqlalchemy import exists, text
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session

from agentic.toon import encode_toon, summarize_session_with_toon
from app.config.settings import get_settings
from app.db.session import engine
from app.models.agent_review import ChatAnalysis, ChatMessage, ChatSession

logger = logging.getLogger("app.chat_summary")
IDLE_MINUTES = 15
SUMMARY_BATCH_SIZE = 10
USER_ANALYSIS_BATCH_SIZE = 5
CHUNK_CHAR_LIMIT = 12000


class ChatSummaryService:
    """Claim idle sessions, summarize via TOON, and consolidate 5-session user_summary rows."""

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
                      AND summary_status IN ('pending', 'failed')
                    ORDER BY updated_at ASC
                    LIMIT :batch_size
                    FOR UPDATE SKIP LOCKED
                """),
                {
                    "idle_minutes": IDLE_MINUTES,
                    "batch_size": batch_size,
                },
            ).all()
            for session_id, source_updated_at in rows:
                conn.execute(
                    text("""
                        UPDATE public.chat_sessions
                        SET summary_status = 'generating'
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
            except Exception:
                logger.exception("Unable to summarize idle chat session %s", session_id)
                with engine.begin() as conn:
                    conn.execute(
                        text("""
                            UPDATE public.chat_sessions
                            SET summary_status = 'failed'
                            WHERE id = :session_id
                              AND summary_status = 'generating'
                              AND updated_at = :source_updated_at
                        """),
                        {
                            "session_id": session_id,
                            "source_updated_at": source_updated_at,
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
        toon_res = summarize_session_with_toon(
            turns,
            groq_api_key=api_key,
            model=settings.AGENT_MODEL or settings.GROQ_MODEL,
        )
        return str(toon_res.get("summary") or "").strip()

    @classmethod
    def _synthesize_user_batch_summary(
        cls,
        batch_sessions: Sequence[Dict[str, Any]],
        *,
        batch_index: int,
    ) -> str:
        """Compile 5 session summaries into one friendly long-term user_summary row."""
        toon_block = encode_toon(
            {
                "batch_index": batch_index,
                "session_count": len(batch_sessions),
                "sessions": [
                    {
                        "index": i,
                        "title": str(item.get("title") or "Session")[:90],
                        "risk": str(item.get("risk_level") or "low")[:20],
                        "summary": " ".join(str(item.get("summary") or "").split())[:320],
                    }
                    for i, item in enumerate(batch_sessions, start=1)
                ],
            }
        )
        settings = get_settings()
        api_key = settings.GROQ_API_KEY
        if api_key and not os.getenv("PYTEST_CURRENT_TEST"):
            try:
                from groq import Groq

                client = Groq(api_key=api_key, timeout=45, max_retries=1)
                model = settings.AGENT_MODEL or settings.GROQ_MODEL
                response = client.chat.completions.create(
                    model=model,
                    temperature=0.25,
                    max_tokens=700,
                    messages=[
                        {
                            "role": "system",
                            "content": (
                                "You are building a user's long-term conversational memory for SiteSense "
                                "from 5 consecutive chat sessions encoded in TOON format. Summarize recurring "
                                "sites, frequent safety/compliance interests, unresolved follow-ups, key findings, "
                                "and the user's preferred conversational style/tone so future replies feel warm, "
                                "friendly, and naturally personalized. Do not invent facts."
                            ),
                        },
                        {
                            "role": "user",
                            "content": f"Create a cohesive long-term user_summary from this 5-session batch:\n\n{toon_block}",
                        },
                    ],
                )
                text_out = (response.choices[0].message.content or "").strip()
                if text_out:
                    return text_out
            except Exception:
                logger.warning("Groq batch synthesis unavailable; falling back to structured TOON user summary")

        titles = [str(item.get("title") or "Session") for item in batch_sessions]
        highlights = [
            f"[{i}] {str(item.get('title') or 'Session')}: {' '.join(str(item.get('summary') or '').split())[:180]}"
            for i, item in enumerate(batch_sessions, start=1)
        ]
        return (
            f"User Long-Term Memory (Sessions Batch {batch_index}, covering {len(batch_sessions)} chats: "
            f"{', '.join(titles)}): " + " | ".join(highlights)
        )

    @classmethod
    def sync_user_chat_analysis_batches(
        cls,
        db_or_conn: Union[Session, Connection],
        user_id: Optional[uuid.UUID],
    ) -> int:
        """Ensure 1 chat_analysis row exists for every complete batch of 5 user sessions."""
        if user_id is None:
            return 0

        if isinstance(db_or_conn, Session):
            sess = db_or_conn
        else:
            sess = Session(bind=db_or_conn)

        bind = sess.get_bind()
        if bind is not None and bind.dialect.name == "postgresql":
            sess.execute(
                text("SELECT pg_advisory_xact_lock(hashtext(CAST(:lock_key AS text))::bigint)"),
                {"lock_key": f"user-analysis:{user_id}"},
            )

        has_messages_sq = exists().where(ChatMessage.session_id == ChatSession.id)
        user_sessions = (
            sess.query(ChatSession)
            .filter(
                ChatSession.user_id == user_id,
                ChatSession.is_active.is_(True),
                has_messages_sq,
            )
            .order_by(ChatSession.created_at.asc(), ChatSession.id.asc())
            .all()
        )

        complete_batches = len(user_sessions) // USER_ANALYSIS_BATCH_SIZE
        if complete_batches <= 0:
            return 0

        existing_batches = {
            int(row[0])
            for row in sess.query(ChatAnalysis.batch_index)
            .filter(ChatAnalysis.user_id == user_id)
            .all()
            if row[0] is not None
        }

        created_count = 0
        for batch_idx in range(1, complete_batches + 1):
            if batch_idx in existing_batches:
                continue

            start_idx = (batch_idx - 1) * USER_ANALYSIS_BATCH_SIZE
            chunk = user_sessions[start_idx : start_idx + USER_ANALYSIS_BATCH_SIZE]
            chunk_payload: List[Dict[str, Any]] = []
            risks: List[str] = []
            safety_actions: List[str] = []

            for cs in chunk:
                msgs = (
                    sess.query(ChatMessage)
                    .filter(ChatMessage.session_id == cs.id)
                    .order_by(ChatMessage.started_at.asc(), ChatMessage.serial_no.asc())
                    .all()
                )
                session_summary = (cs.summary or "").strip()
                if not session_summary and msgs:
                    turns = [
                        {
                            "user_message": m.user_message,
                            "assistant_response": m.assistant_response,
                            "route": m.route,
                            "risk_level": m.risk_level,
                        }
                        for m in msgs
                    ]
                    toon_res = summarize_session_with_toon(turns, session_title=cs.title)
                    session_summary = str(toon_res.get("summary") or "").strip()
                    if session_summary:
                        cs.summary = session_summary
                        if not cs.summary_status or cs.summary_status == "pending":
                            cs.summary_status = "completed"

                row_risks = [str(m.risk_level or "").lower() for m in msgs if m.risk_level]
                session_risk = (
                    "high"
                    if "high" in row_risks
                    else ("medium" if "medium" in row_risks else "low")
                )
                risks.append(session_risk)
                for m in reversed(msgs):
                    if m.safety_action:
                        safety_actions.append(m.safety_action)
                        break

                chunk_payload.append(
                    {
                        "session_id": str(cs.id),
                        "title": cs.title,
                        "summary": session_summary or cs.title,
                        "risk_level": session_risk,
                    }
                )

            agg_risk = "high" if "high" in risks else ("medium" if "medium" in risks else "low")
            agg_action = safety_actions[-1] if safety_actions else (
                "Immediate supervisor verification and corrective action required."
                if agg_risk == "high"
                else "Continue standard operational monitoring."
            )
            user_summary = cls._synthesize_user_batch_summary(chunk_payload, batch_index=batch_idx)

            sess.add(
                ChatAnalysis(
                    user_id=user_id,
                    session_id=chunk[-1].id,
                    batch_index=batch_idx,
                    session_count=len(chunk),
                    session_ids=[str(cs.id) for cs in chunk],
                    user_summary=user_summary,
                    risk_level=agg_risk,
                    safety_action=agg_action,
                    recommanded_followups={
                        "batch_index": batch_idx,
                        "session_count": len(chunk),
                        "session_titles": [cs.title for cs in chunk],
                        "summary_generated": True,
                    },
                )
            )
            created_count += 1

        if created_count:
            sess.flush()
        return created_count

    @classmethod
    def _save_summary(cls, session_id: uuid.UUID, source_updated_at: datetime, summary: str) -> None:
        with engine.begin() as conn:
            session_row = conn.execute(
                text("""
                    UPDATE public.chat_sessions
                    SET summary = :summary,
                        summary_status = 'completed'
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
                conn.execute(
                    text("""
                        UPDATE public.chat_sessions
                        SET summary_status = 'pending'
                        WHERE id = :session_id AND summary_status = 'generating'
                    """),
                    {"session_id": session_id},
                )
                return

            cls.sync_user_chat_analysis_batches(conn, session_row.user_id)
