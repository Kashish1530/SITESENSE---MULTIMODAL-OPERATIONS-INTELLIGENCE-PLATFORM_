"""Generate and persist TOON idle session summaries and 5-session user long-term summaries."""

from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple, Union
import uuid

from sqlalchemy import bindparam, exists, text
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session

from agentic.toon import (
    encode_toon,
    ensure_long_term_summary_prefix,
    ensure_short_term_summary_prefix,
    is_groq_rate_limited,
    is_rate_limit_error,
    mark_groq_rate_limited,
    summarize_session_with_toon,
)
from app.config.settings import get_settings
from app.db.session import engine
from app.models.agent_review import ChatAnalysis, ChatMessage, ChatSession
from app.models.users_sites import Site, User

logger = logging.getLogger("app.chat_summary")
IDLE_MINUTES = 10
SUMMARY_BATCH_SIZE = 10
USER_ANALYSIS_BATCH_SIZE = 5
CHUNK_CHAR_LIMIT = 12000

_HAZARD_TERMS = (
    "forklift",
    "obstacle",
    "safety helmet",
    "helmet",
    "safety vest",
    "vest",
    "fire hose",
    "fire-hose",
    "fire extinguisher",
    "spill",
    "walkway",
    "machinery",
    "pallet",
    "safety cone",
    "ppe",
    "blockage",
    "intrusion",
    "guardrail",
    "ladder",
    "signage",
    "emergency exit",
    "smoke",
    "leak",
)


class ChatSummaryService:
    """Claim idle sessions, summarize via TOON, and consolidate 5-session user_summary rows."""

    @classmethod
    def process_idle_sessions(cls, batch_size: int = SUMMARY_BATCH_SIZE) -> int:
        if engine.dialect.name != "postgresql":
            return 0
        claimed: List[Tuple[uuid.UUID, datetime, Optional[str]]] = []
        with engine.begin() as conn:
            rows = conn.execute(
                text("""
                    SELECT session_id, updated_at, summary
                    FROM public.chat_sessions
                    WHERE is_active = true
                      AND EXISTS (
                          SELECT 1 FROM public.chat_messages cm
                          WHERE cm.session_id = chat_sessions.session_id
                      )
                      AND COALESCE(
                          (
                              SELECT MAX(cm.started_at)
                              FROM public.chat_messages cm
                              WHERE cm.session_id = chat_sessions.session_id
                          ),
                          chat_sessions.updated_at
                      ) <= CURRENT_TIMESTAMP - (:idle_minutes * INTERVAL '1 minute')
                      AND (
                          summary_status IN ('pending', 'failed')
                          OR summary IS NULL
                          OR TRIM(summary) = ''
                          OR (
                              SELECT MAX(cm.started_at)
                              FROM public.chat_messages cm
                              WHERE cm.session_id = chat_sessions.session_id
                          ) > chat_sessions.updated_at
                      )
                    ORDER BY updated_at ASC
                    LIMIT :batch_size
                    FOR UPDATE SKIP LOCKED
                """),
                {
                    "idle_minutes": IDLE_MINUTES,
                    "batch_size": batch_size,
                },
            ).all()
            for row in rows:
                session_id = row[0]
                source_updated_at = row[1]
                prior_summary = row[2] if len(row) > 2 else None
                conn.execute(
                    text("""
                        UPDATE public.chat_sessions
                        SET summary_status = 'generating'
                        WHERE session_id = :session_id
                    """),
                    {"session_id": session_id},
                )
                claimed.append((session_id, source_updated_at, prior_summary))

        processed = 0
        for session_id, source_updated_at, prior_summary in claimed:
            try:
                turns = cls._load_turns(session_id)
                if not turns:
                    summary = ensure_short_term_summary_prefix("")
                else:
                    try:
                        summary = cls._summarize(turns, prior_session_summary=prior_summary)
                    except TypeError:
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
                            WHERE session_id = :session_id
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
    def _format_findings_summary(
        findings_rows: Sequence[Tuple[Optional[str], Optional[str], Optional[str], Optional[str]]]
    ) -> str:
        """Condense compliance findings rows [(severity, status, title, description)] into a brief summary."""
        if not findings_rows:
            return ""
        failed = [r for r in findings_rows if str(r[1] or "").lower() == "fail"]
        target = failed if failed else list(findings_rows)
        snippets: List[str] = []
        seen: Set[str] = set()
        for sev, status, _title, desc in target:
            txt = " ".join(str(desc or _title or "").split()).strip(" .")
            if not txt:
                continue
            key = txt.lower()
            if key in seen:
                continue
            seen.add(key)
            sev_tag = f"[{sev}] " if sev else ""
            snippets.append(f"{sev_tag}{txt}"[:110])
            if len(snippets) >= 3:
                break
        if not snippets:
            return ""
        prefix = f"{len(failed)} failed finding(s): " if failed else f"{len(target)} finding(s): "
        extra = f" (+{len(target) - len(snippets)} more)" if len(target) > len(snippets) else ""
        return (prefix + "; ".join(snippets) + extra)[:340]

    @classmethod
    def _load_turns(cls, session_id: uuid.UUID) -> List[Dict[str, Any]]:
        with engine.connect() as conn:
            rows = conn.execute(
                text("""
                    SELECT cm.user_message,
                           cm.assistant_response,
                           cm.started_at,
                           cm.attached_media_id,
                           cm.route,
                           cm.intent_label,
                           cm.risk_level,
                           cm.safety_action,
                           cm.citations,
                           cm.tool_name,
                           cm.result,
                           cm.rag_used,
                           cm.confidence_score,
                           COALESCE(
                               (
                                   SELECT MAX(d.summary)
                                   FROM public.detections d
                                   WHERE d.message_id = cm.chat_message_id
                                      OR (cm.attached_media_id IS NOT NULL AND d.media_id = cm.attached_media_id)
                               ),
                               (
                                   SELECT m.metadata->>'detection_summary_text'
                                   FROM public.media m
                                   WHERE m.media_id = cm.attached_media_id
                                   LIMIT 1
                               )
                           ) AS detection_summary
                    FROM public.chat_messages cm
                    WHERE cm.session_id = :session_id
                    ORDER BY cm.started_at ASC, cm.serial_no ASC
                """),
                {"session_id": session_id},
            ).mappings().all()

            turns = [dict(row) for row in rows]
            media_ids = list({r["attached_media_id"] for r in turns if r.get("attached_media_id")})
            findings_by_media: Dict[uuid.UUID, List[Tuple[Optional[str], Optional[str], Optional[str], Optional[str]]]] = {}
            if media_ids:
                f_rows = conn.execute(
                    text("""
                        SELECT f.media_id, f.severity, f.status, f.title, f.description
                        FROM public.findings f
                        WHERE f.media_id IN :media_ids
                        ORDER BY f.created_at ASC
                    """).bindparams(bindparam("media_ids", expanding=True)),
                    {"media_ids": media_ids},
                ).all()
                for mid, sev, st, title, desc in f_rows:
                    findings_by_media.setdefault(mid, []).append((sev, st, title, desc))

            for t in turns:
                mid = t.get("attached_media_id")
                if mid and mid in findings_by_media:
                    fs = cls._format_findings_summary(findings_by_media[mid])
                    if fs:
                        t["findings_summary"] = fs
        return turns

    @classmethod
    def build_turn_dicts_with_detections(
        cls, db: Session, messages: Sequence[ChatMessage]
    ) -> List[Dict[str, Any]]:
        """Serialize ChatMessage turns enriched with CV detections, findings/violations, RAG, and tool results."""
        from sqlalchemy import or_
        from app.models.computer_vision import Detection
        from app.models.inspections_media import Media
        from app.models.knowledge_compliance import Finding

        msg_ids = [m.id for m in messages if m.id]
        media_ids = [m.attached_media_id for m in messages if m.attached_media_id]
        det_by_msg: Dict[uuid.UUID, str] = {}
        det_by_media: Dict[uuid.UUID, str] = {}
        findings_by_media: Dict[uuid.UUID, List[Tuple[Optional[str], Optional[str], Optional[str], Optional[str]]]] = {}

        if msg_ids or media_ids:
            conds = []
            if msg_ids:
                conds.append(Detection.message_id.in_(msg_ids))
            if media_ids:
                conds.append(Detection.media_id.in_(media_ids))
            det_rows = (
                db.query(Detection.message_id, Detection.media_id, Detection.summary)
                .filter(or_(*conds), Detection.summary.isnot(None))
                .all()
            )
            for mid, med_id, summary_txt in det_rows:
                if not summary_txt:
                    continue
                if mid and mid not in det_by_msg:
                    det_by_msg[mid] = summary_txt
                if med_id and med_id not in det_by_media:
                    det_by_media[med_id] = summary_txt

            if media_ids:
                missing_media_ids = [uid for uid in media_ids if uid not in det_by_media]
                if missing_media_ids:
                    for med in db.query(Media).filter(Media.id.in_(missing_media_ids)).all():
                        meta = med.metadata_json if isinstance(med.metadata_json, dict) else {}
                        txt = str(meta.get("detection_summary_text") or "").strip()
                        if txt:
                            det_by_media[med.id] = txt

                for f_row in (
                    db.query(Finding.media_id, Finding.severity, Finding.status, Finding.title, Finding.reasoning)
                    .filter(Finding.media_id.in_(media_ids))
                    .all()
                ):
                    f_mid, f_sev, f_st, f_title, f_desc = f_row
                    if f_mid is not None:
                        findings_by_media.setdefault(f_mid, []).append((f_sev, f_st, f_title, f_desc))

        turns: List[Dict[str, Any]] = []
        for m in messages:
            det_summary = det_by_msg.get(m.id) or (
                det_by_media.get(m.attached_media_id) if m.attached_media_id else None
            )
            findings_summary = (
                cls._format_findings_summary(findings_by_media[m.attached_media_id])
                if m.attached_media_id and m.attached_media_id in findings_by_media
                else ""
            )
            turn: Dict[str, Any] = {
                "user_message": m.user_message,
                "assistant_response": m.assistant_response,
                "route": m.route,
                "risk_level": m.risk_level,
                "safety_action": m.safety_action,
                "citations": m.citations,
                "tool_name": m.tool_name,
                "result": m.result,
                "rag_used": m.rag_used,
                "confidence_score": m.confidence_score,
            }
            if det_summary:
                turn["detection_summary"] = det_summary
            if findings_summary:
                turn["findings_summary"] = findings_summary
            turns.append(turn)
        return turns

    @classmethod
    def _summarize(
        cls,
        turns: Sequence[Dict[str, Any]],
        *,
        prior_session_summary: Optional[str] = None,
    ) -> str:
        settings = get_settings()
        api_key = settings.GROQ_API_KEY
        toon_res = summarize_session_with_toon(
            turns,
            prior_session_summary=prior_session_summary,
            groq_api_key=api_key,
            model=settings.AGENT_MODEL or settings.GROQ_MODEL,
        )
        return ensure_short_term_summary_prefix(str(toon_res.get("summary") or "").strip())

    @staticmethod
    def _clip_clean(text_val: str, limit: int) -> str:
        """Truncate text cleanly on sentence or word boundary without mid-word cuts."""
        clean = " ".join(str(text_val or "").split()).strip()
        if len(clean) <= limit:
            return clean
        cut = clean[:limit].rsplit(" ", 1)[0].rstrip(" ,;:-")
        return cut + "..." if cut else clean[:limit]

    @staticmethod
    def _complete_sentences(text_val: str, limit: int = 320) -> str:
        """Return 1-2 complete grammatically ended sentences within limit."""
        clean = " ".join(str(text_val or "").split()).strip()
        if not clean:
            return ""
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", clean) if s.strip()]
        chosen: List[str] = []
        total = 0
        for s in sentences:
            if not s.endswith((".", "!", "?")):
                s = s.rstrip(" ,;:-") + "."
            add_len = len(s) + (1 if chosen else 0)
            if chosen and total + add_len > limit:
                break
            if not chosen and len(s) > limit:
                s = s[:limit].rsplit(" ", 1)[0].rstrip(" ,;:-.") + "."
            chosen.append(s)
            total += add_len
            if len(chosen) >= 2:
                break
        if chosen:
            return " ".join(chosen)
        cut = clean[:limit].rsplit(" ", 1)[0].rstrip(" ,;:-.")
        return (cut + ".") if cut else ""

    @classmethod
    def _normalize_user_facts(
        cls,
        raw_facts: Dict[str, Any],
        fallback: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Enforce exact ordered schema for user_facts derived solely from sessions data."""
        lang = str(raw_facts.get("preferred_language") or fallback["preferred_language"]).strip().lower()[:16] or "en"
        style_raw = str(raw_facts.get("communication_style") or fallback["communication_style"]).strip().lower()
        style = re.sub(r"[^a-z0-9_]+", "_", style_raw).strip("_")[:60] or str(fallback["communication_style"])

        focus_src = raw_facts.get("primary_focus") if isinstance(raw_facts.get("primary_focus"), list) else fallback["primary_focus"]
        focus_clean: List[str] = []
        seen_f: Set[str] = set()
        for item in focus_src:
            txt = " ".join(str(item or "").split()).strip(" .,-;:")
            if not txt:
                continue
            key = txt.lower()
            if key in seen_f:
                continue
            seen_f.add(key)
            # Normalize capitalization cleanly while preserving acronyms like PPE/SOP
            words = [
                w if (w.isupper() and len(w) <= 4) else w.capitalize()
                for w in txt.split()
            ]
            focus_clean.append(" ".join(words)[:70])
            if len(focus_clean) >= 4:
                break
        if not focus_clean:
            focus_clean = list(fallback["primary_focus"])

        ctx_raw = str(raw_facts.get("key_user_context") or "").strip()
        if ctx_raw:
            ctx_raw = re.sub(
                r"\bthe user is (?:a |an )?(?:sitesense\s+)?(?:operations\s+)?agent\b",
                "The user is focused on site operations and safety",
                ctx_raw,
                flags=re.IGNORECASE,
            )
            ctx_raw = re.sub(
                r"\bsitesense\s+operations\s+agent\b",
                "SiteSense assistant",
                ctx_raw,
                flags=re.IGNORECASE,
            )
        ctx_clean = cls._complete_sentences(ctx_raw, 340) if ctx_raw else ""
        if not ctx_clean:
            ctx_clean = cls._complete_sentences(str(fallback["key_user_context"]), 340)

        return {
            "preferred_language": lang,
            "communication_style": style,
            "primary_focus": focus_clean,
            "key_user_context": ctx_clean,
        }

    @classmethod
    def _refine_user_facts_with_llm(
        cls,
        *,
        batch_sessions: Sequence[Dict[str, Any]],
        user_summary: str,
        baseline_facts: Dict[str, Any],
        baseline_unresolved: List[str],
        use_llm: bool = True,
    ) -> Tuple[Dict[str, Any], List[str]]:
        """Optionally enrich user_facts and unresolved_topics strictly from session conversations via LLM JSON."""
        settings = get_settings()
        api_key = settings.GROQ_API_KEY
        chosen_model = settings.AGENT_MODEL or settings.GROQ_MODEL
        if not use_llm or os.getenv("PYTEST_CURRENT_TEST"):
            return cls._normalize_user_facts(baseline_facts, baseline_facts), baseline_unresolved

        compact_sessions = [
            {
                "title": str(item.get("title") or "")[:90],
                "risk": str(item.get("risk_level") or "low"),
                "summary": " ".join(str(item.get("summary") or "").split())[:280],
                "user_queries": [
                    " ".join(str(q).split())[:160]
                    for q in (item.get("user_queries") or [])[:4]
                ],
            }
            for item in batch_sessions
        ]
        payload = {
            "user_summary": user_summary,
            "sessions": compact_sessions,
        }
        try:
            from genai.llm_client import build_llm_targets, call_chat_completion

            targets = build_llm_targets(
                groq_api_key=api_key or "",
                groq_models=[chosen_model, settings.GROQ_MODEL],
                include_groq=bool(api_key) and not is_groq_rate_limited(),
                timeout=45.0,
            )
            if not targets:
                return cls._normalize_user_facts(baseline_facts, baseline_facts), baseline_unresolved

            response, _target = call_chat_completion(
                targets,
                temperature=0.15,
                max_tokens=1500,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "Extract a clean, structured long-term user profile JSON for SiteSense STRICTLY from the provided sessions data. "
                            "Do NOT use any external profile info (never output personal names, companies, or job titles not explicitly stated by the user, and never confuse the AI assistant with the user). "
                            "Return strictly a single valid JSON object (no markdown fences, no commentary) with keys: "
                            "preferred_language (lowercase ISO code inferred from the user's messages, e.g. en, es, hi), "
                            "communication_style (concise snake_case label describing how the user interacts, e.g. concise_verification, exploratory_audit, bilingual_safety_checks), "
                            "primary_focus (array of 2-4 crisp Title Case safety/compliance themes the user focused on), "
                            "key_user_context (1-2 clean, complete third-person sentences starting with 'The user...' summarizing their recurring topics, priorities, and expected response style, ending with a period), "
                            "unresolved_topics (array of 0-4 short concrete open follow-up items explicitly pending across the sessions; empty array if none)."
                        ),
                    },
                    {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
                ],
            )
            raw = (response.choices[0].message.content or "").strip()
            if not raw:
                return cls._normalize_user_facts(baseline_facts, baseline_facts), baseline_unresolved
            if raw.startswith("```"):
                raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.DOTALL).strip()
            if not raw.startswith("{"):
                m_obj = re.search(r"\{.*\}", raw, flags=re.DOTALL)
                if m_obj:
                    raw = m_obj.group(0)
            parsed = json.loads(raw)
            if not isinstance(parsed, dict):
                return cls._normalize_user_facts(baseline_facts, baseline_facts), baseline_unresolved

            merged = cls._normalize_user_facts(parsed, baseline_facts)
            unresolved_out = baseline_unresolved
            if isinstance(parsed.get("unresolved_topics"), list):
                unresolved_out = [
                    cls._clip_clean(str(x), 200)
                    for x in parsed["unresolved_topics"]
                    if str(x).strip()
                ][:5]

            return merged, unresolved_out
        except Exception as exc:
            if is_rate_limit_error(exc):
                mark_groq_rate_limited(exc)
            logger.warning("Groq user_facts extraction unavailable (%s); using deterministic extraction", exc)
            return cls._normalize_user_facts(baseline_facts, baseline_facts), baseline_unresolved

    @classmethod
    def _extract_structured_batch_context(
        cls,
        batch_sessions: Sequence[Dict[str, Any]],
        user_summary: str,
        *,
        use_llm: bool = True,
    ) -> Dict[str, Any]:
        """Extract dedicated columns (hazard_classes, unresolved_topics, user_facts) purely from sessions."""
        combined_parts = [user_summary or ""]
        user_queries: List[str] = []
        for item in batch_sessions:
            title = " ".join(str(item.get("title") or "").split()).strip()
            if title:
                combined_parts.append(title)
            combined_parts.append(str(item.get("summary") or ""))
            for q in item.get("user_queries") or []:
                q_clean = " ".join(str(q).split()).strip()
                if q_clean:
                    user_queries.append(q_clean)
                    combined_parts.append(q_clean)
        corpus = " ".join(combined_parts)
        corpus_low = corpus.lower()

        hazards_out: List[str] = []
        for term in _HAZARD_TERMS:
            if term in corpus_low:
                norm = term.replace("-", " ")
                if norm not in hazards_out:
                    hazards_out.append(norm)

        user_q_low = " ".join(user_queries).lower()
        pref_lang = "en"
        if any(tok in user_q_low or tok in corpus_low for tok in ("spanish", "español", "hola")):
            pref_lang = "es"
        elif any(tok in user_q_low or tok in corpus_low for tok in ("hindi", "नमस्ते")):
            pref_lang = "hi"

        unresolved: List[str] = []
        for sent in re.split(r"(?<=[.!?])\s+", user_summary or ""):
            s_low = sent.lower()
            if any(
                kw in s_low
                for kw in (
                    "unresolved",
                    "remains to be",
                    "follow-up",
                    "follow‑up",
                    "pending",
                    "needs verification",
                    "requires verification",
                    "not yet",
                )
            ):
                clean_sent = " ".join(sent.split()).strip()
                if clean_sent and clean_sent not in unresolved:
                    unresolved.append(clean_sent[:220])

        avg_q_len = (
            sum(len(q) for q in user_queries) / len(user_queries)
            if user_queries
            else 0
        )
        comm_style = (
            "concise_verification"
            if avg_q_len <= 60
            else "detailed_inspection_review"
        )
        primary_focus = [
            f"{h.title()} Monitoring" for h in hazards_out[:3]
        ] or ["General Site Safety", "Compliance Verification"]

        summary_clean = re.sub(
            r"^In previous Session the user has discussed about\s*",
            "The user discussed ",
            " ".join((user_summary or "").split()).strip(),
            flags=re.IGNORECASE,
        )
        baseline_facts: Dict[str, Any] = {
            "preferred_language": pref_lang,
            "communication_style": comm_style,
            "primary_focus": primary_focus,
            "key_user_context": cls._complete_sentences(summary_clean, 340),
        }
        user_facts, unresolved_final = cls._refine_user_facts_with_llm(
            batch_sessions=batch_sessions,
            user_summary=user_summary,
            baseline_facts=baseline_facts,
            baseline_unresolved=unresolved,
            use_llm=use_llm,
        )

        return {
            "hazard_classes": hazards_out[:12],
            "unresolved_topics": unresolved_final[:5],
            "user_facts": user_facts,
        }

    @classmethod
    def _synthesize_user_batch_summary(
        cls,
        batch_sessions: Sequence[Dict[str, Any]],
        *,
        batch_index: int,
        use_llm: bool = True,
    ) -> str:
        """Compile 5 session summaries into one plain-text long-term user_summary paragraph."""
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
        chosen_model = settings.AGENT_MODEL or settings.GROQ_MODEL
        if use_llm and not os.getenv("PYTEST_CURRENT_TEST"):
            try:
                from genai.llm_client import build_llm_targets, call_chat_completion

                targets = build_llm_targets(
                    groq_api_key=api_key or "",
                    groq_models=[chosen_model, settings.GROQ_MODEL],
                    include_groq=bool(api_key) and not is_groq_rate_limited(),
                    timeout=45.0,
                )
                if targets:
                    response, _target = call_chat_completion(
                        targets,
                        temperature=0.25,
                        max_tokens=1500,
                        messages=[
                            {
                                "role": "system",
                                "content": (
                                    "You are building a user's long-term conversational memory for SiteSense "
                                    "from 5 consecutive chat sessions encoded in TOON format. Write ONE cohesive "
                                    "warm plain-text paragraph of 3 to 5 natural sentences. STRICTLY DO NOT use "
                                    "Markdown tables, pipes, bold text, headings, bullet points, or numbered labels. "
                                    "Start immediately with the exact words 'In previous Session the user has discussed about ' "
                                    "and weave together recurring sites, frequent safety/compliance interests, key visual "
                                    "findings, unresolved follow-ups, and preferred conversational tone so future replies "
                                    "feel continuous, warm, and naturally personalized. Do not invent facts."
                                ),
                            },
                            {
                                "role": "user",
                                "content": f"Create a single plain-text long-term user_summary paragraph from this 5-session batch:\n\n{toon_block}",
                            },
                        ],
                    )
                    text_out = (response.choices[0].message.content or "").strip()
                    if text_out:
                        return ensure_long_term_summary_prefix(text_out)
            except Exception as exc:
                if is_rate_limit_error(exc):
                    mark_groq_rate_limited(exc)
                logger.warning("LLM batch synthesis unavailable; falling back to structured TOON user summary")

        session_clauses: List[str] = []
        for item in batch_sessions:
            title_txt = " ".join(str(item.get("title") or "Session").split()).strip(" .:-")
            raw_sum = ensure_short_term_summary_prefix(str(item.get("summary") or ""))
            prefix_low = "the user has discussed about "
            if raw_sum.lower().startswith(prefix_low):
                raw_sum = raw_sum[len(prefix_low) :].strip()
            snippet = raw_sum[:160].rstrip(" .,;:-")
            if snippet and title_txt.lower() not in snippet.lower():
                session_clauses.append(f"{title_txt} ({snippet})")
            elif snippet:
                session_clauses.append(snippet)
            else:
                session_clauses.append(title_txt)

        fallback_body = (
            ", ".join(session_clauses)
            + f" across {len(batch_sessions)} sessions in Batch {batch_index}."
        )
        return ensure_long_term_summary_prefix(fallback_body)

    @classmethod
    def sync_user_chat_analysis_batches(
        cls,
        db_or_conn: Union[Session, Connection],
        user_id: Optional[uuid.UUID],
        *,
        use_llm: bool = True,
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

        user_row = (
            sess.query(User.company_id, User.site_id)
            .filter(User.id == user_id)
            .first()
        )
        user_company_id: Optional[uuid.UUID] = user_row[0] if user_row else None
        user_default_site_id: Optional[uuid.UUID] = user_row[1] if user_row else None
        company_sites: List[Tuple[uuid.UUID, str]] = []
        if user_company_id is not None:
            company_sites = [
                (s_id, s_name)
                for s_id, s_name in sess.query(Site.id, Site.name)
                .filter(Site.company_id == user_company_id)
                .all()
                if s_name
            ]
        all_sites: List[Tuple[uuid.UUID, str]] = [
            (s_id, s_name)
            for s_id, s_name in sess.query(Site.id, Site.name).all()
            if s_name
        ]

        from app.models.inspections_media import Media

        created_count = 0
        for batch_idx in range(1, complete_batches + 1):
            if batch_idx in existing_batches:
                continue

            start_idx = (batch_idx - 1) * USER_ANALYSIS_BATCH_SIZE
            chunk = user_sessions[start_idx : start_idx + USER_ANALYSIS_BATCH_SIZE]
            chunk_payload: List[Dict[str, Any]] = []
            risks: List[str] = []
            safety_actions: List[str] = []
            batch_site_ids: Set[uuid.UUID] = set()
            batch_media_ids: Set[uuid.UUID] = set()

            ordered_site_ids: List[uuid.UUID] = []
            for cs in chunk:
                if cs.site_id is not None and cs.site_id not in ordered_site_ids:
                    ordered_site_ids.append(cs.site_id)
                    batch_site_ids.add(cs.site_id)

                msgs = (
                    sess.query(ChatMessage)
                    .filter(ChatMessage.session_id == cs.id)
                    .order_by(ChatMessage.started_at.asc(), ChatMessage.serial_no.asc())
                    .all()
                )
                for m in msgs:
                    if m.site_id is not None and m.site_id not in ordered_site_ids:
                        ordered_site_ids.append(m.site_id)
                        batch_site_ids.add(m.site_id)
                    if m.attached_media_id is not None:
                        batch_media_ids.add(m.attached_media_id)
                session_summary = (cs.summary or "").strip()
                if not session_summary and msgs:
                    turns = cls.build_turn_dicts_with_detections(sess, msgs)
                    toon_res = summarize_session_with_toon(turns, session_title=cs.title, use_llm=use_llm)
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
                        "user_queries": [
                            m.user_message for m in msgs if m.user_message
                        ],
                    }
                )

            agg_risk = "high" if "high" in risks else ("medium" if "medium" in risks else "low")
            agg_action = safety_actions[-1] if safety_actions else (
                "Immediate supervisor verification and corrective action required."
                if agg_risk == "high"
                else "Continue standard operational monitoring."
            )
            user_summary = cls._synthesize_user_batch_summary(
                chunk_payload, batch_index=batch_idx, use_llm=use_llm
            )

            if batch_media_ids:
                for (med_site_id,) in (
                    sess.query(Media.site_id)
                    .filter(Media.id.in_(list(batch_media_ids)), Media.site_id.isnot(None))
                    .all()
                ):
                    if med_site_id is not None and med_site_id not in ordered_site_ids:
                        ordered_site_ids.append(med_site_id)
                        batch_site_ids.add(med_site_id)

            # Resolve single primary site_id FK from sessions, media, or site name mentions
            corpus_low = (
                user_summary
                + " "
                + " ".join(
                    p["summary"] + " " + " ".join(p.get("user_queries") or [])
                    for p in chunk_payload
                )
            ).lower()
            for s_id, s_name in company_sites:
                if s_name.lower() in corpus_low and s_id not in ordered_site_ids:
                    ordered_site_ids.append(s_id)
                    batch_site_ids.add(s_id)
            for s_id, s_name in all_sites:
                if s_name.lower() in corpus_low and s_id not in ordered_site_ids:
                    ordered_site_ids.append(s_id)
                    batch_site_ids.add(s_id)

            if not ordered_site_ids:
                if user_default_site_id is not None:
                    ordered_site_ids.append(user_default_site_id)
                elif company_sites:
                    ordered_site_ids.append(company_sites[0][0])

            resolved_company_id = user_company_id
            if resolved_company_id is None and ordered_site_ids:
                first_site = (
                    sess.query(Site.company_id)
                    .filter(Site.id == ordered_site_ids[0])
                    .first()
                )
                if first_site:
                    resolved_company_id = first_site[0]

            extracted = cls._extract_structured_batch_context(
                chunk_payload,
                user_summary,
                use_llm=use_llm,
            )

            sess.add(
                ChatAnalysis(
                    user_id=user_id,
                    company_id=resolved_company_id,
                    session_id=chunk[-1].id if chunk else None,
                    site_id=ordered_site_ids[0] if ordered_site_ids else None,
                    site_ids=[str(sid) for sid in ordered_site_ids],
                    session_ids=[str(cs.id) for cs in chunk],
                    batch_index=batch_idx,
                    session_count=len(chunk),
                    hazard_classes=extracted["hazard_classes"],
                    unresolved_topics=extracted["unresolved_topics"],
                    user_facts=extracted["user_facts"],
                    user_summary=user_summary,
                    risk_level=agg_risk,
                    safety_action=agg_action,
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
                    summary_status = 'completed',
                    updated_at = GREATEST(
                        updated_at,
                        COALESCE(
                            (
                                SELECT MAX(cm.started_at)
                                FROM public.chat_messages cm
                                WHERE cm.session_id = :session_id
                            ),
                            updated_at
                        )
                    )
                WHERE session_id = :session_id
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
                        WHERE session_id = :session_id AND summary_status = 'generating'
                    """),
                    {"session_id": session_id},
                )
                return

            cls.sync_user_chat_analysis_batches(conn, session_row.user_id)
