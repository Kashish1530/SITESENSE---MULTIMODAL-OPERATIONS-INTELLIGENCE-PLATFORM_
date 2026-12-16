"""TOON (Token-Oriented Object Notation) encoder and session summary helpers."""

from __future__ import annotations

import logging
import os
import re
import time
from typing import Any, Dict, List, Optional, Sequence

_logger = logging.getLogger("agentic.toon")
_GROQ_COOLDOWN_UNTIL: float = 0.0


def is_groq_rate_limited() -> bool:
    """Return True while background/summary Groq calls are cooling down after HTTP 429."""
    return time.monotonic() < _GROQ_COOLDOWN_UNTIL


def is_rate_limit_error(exc: Exception) -> bool:
    status = getattr(exc, "status_code", None)
    if status == 429:
        return True
    resp = getattr(exc, "response", None)
    if getattr(resp, "status_code", None) == 429:
        return True
    msg = str(exc).lower()
    return "429" in msg or "too many requests" in msg or "rate_limit" in msg or "rate limit" in msg


def mark_groq_rate_limited(exc: Optional[Exception] = None, default_seconds: float = 180.0) -> float:
    """Start or extend a process-wide Groq summary cooldown after HTTP 429."""
    global _GROQ_COOLDOWN_UNTIL
    wait_seconds = default_seconds
    resp = getattr(exc, "response", None) if exc is not None else None
    headers = getattr(resp, "headers", None)
    if headers:
        retry_after = headers.get("retry-after") or headers.get("Retry-After")
        if retry_after is not None:
            try:
                wait_seconds = max(30.0, min(900.0, float(retry_after)))
            except (TypeError, ValueError):
                pass
    _GROQ_COOLDOWN_UNTIL = max(_GROQ_COOLDOWN_UNTIL, time.monotonic() + wait_seconds)
    _logger.warning("Groq summary API rate-limited (429); using TOON fallback for %.0fs.", wait_seconds)
    return wait_seconds


def _escape_toon_scalar(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    text = " ".join(str(value).replace("\r", " ").replace("\n", " ").split())
    if not text:
        return '""'
    needs_quotes = any(ch in text for ch in (",", ":", '"', "{", "}", "[", "]"))
    if needs_quotes:
        escaped = text.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    return text


def encode_toon(value: Any, *, key: Optional[str] = None, indent: int = 0) -> str:
    """Serialize dicts, primitive lists, and tabular row lists into compact TOON format."""
    pad = "  " * indent
    if isinstance(value, dict):
        lines: List[str] = []
        if key is not None:
            lines.append(f"{pad}{key}:")
            child_indent = indent + 1
        else:
            child_indent = indent
        for k, v in value.items():
            lines.append(encode_toon(v, key=str(k), indent=child_indent))
        return "\n".join(line for line in lines if line)

    if isinstance(value, list):
        label = key or "items"
        if not value:
            return f"{pad}{label}[0]:"
        if all(isinstance(row, dict) for row in value):
            cols: List[str] = []
            seen = set()
            for row in value:
                for col_name in row.keys():
                    col_str = str(col_name)
                    if col_str not in seen:
                        seen.add(col_str)
                        cols.append(col_str)
            header = f"{pad}{label}[{len(value)}]{{{','.join(cols)}}}:"
            row_lines = [header]
            for row in value:
                vals = [_escape_toon_scalar(row.get(c)) for c in cols]
                row_lines.append(f"{pad}  {','.join(vals)}")
            return "\n".join(row_lines)
        vals = ",".join(_escape_toon_scalar(v) for v in value)
        return f"{pad}{label}[{len(value)}]: {vals}"

    scalar = _escape_toon_scalar(value)
    if key is not None:
        return f"{pad}{key}: {scalar}"
    return f"{pad}{scalar}"


def _clean_assistant_snippet(text: Any, max_chars: int = 500) -> str:
    """Clean markdown headers/tables from assistant prose before clipping for TOON."""
    cleaned = _sanitize_summary_prose(str(text or ""))
    cleaned = re.sub(r"^Executive Summary\s*[:\-–—]?\s*", "", cleaned, flags=re.IGNORECASE).strip()
    if len(cleaned) <= max_chars:
        return cleaned
    cut = cleaned[:max_chars].rsplit(" ", 1)[0].rstrip(" ,;:-")
    return (cut + "...") if cut else cleaned[:max_chars]


def _format_citations_brief(citations: Any, max_chars: int = 260) -> str:
    """Format RAG policy citations into a compact source/clause list."""
    if not isinstance(citations, (list, tuple)) or not citations:
        return ""
    parts: List[str] = []
    seen: set[str] = set()
    for item in citations:
        if not isinstance(item, dict):
            txt = " ".join(str(item or "").split()).strip()
            if txt and txt.lower() not in seen:
                seen.add(txt.lower())
                parts.append(txt[:90])
            continue
        src = str(
            item.get("source_file") or item.get("document_title") or item.get("title") or ""
        ).strip()
        clause = str(item.get("clause") or item.get("section") or item.get("section_heading") or "").strip()
        page = item.get("page_number") or item.get("page")
        score = item.get("score") or item.get("retrieval_score")
        label = src or clause
        if not label:
            continue
        detail_bits: List[str] = []
        if clause and clause != label:
            detail_bits.append(clause[:50])
        if page is not None:
            detail_bits.append(f"p.{page}")
        if score is not None:
            try:
                detail_bits.append(f"score={float(score):.2f}")
            except (TypeError, ValueError):
                pass
        entry = f"{label} ({', '.join(detail_bits)})" if detail_bits else label
        key = entry.lower()
        if key not in seen:
            seen.add(key)
            parts.append(entry)
        if len(parts) >= 4:
            break
    joined = "; ".join(parts)
    return joined[:max_chars]


def _extract_turn_evidence(turn: Dict[str, Any], max_chars: int = 320) -> Dict[str, str]:
    """Extract compact RAG, DB query, tool, and violation/ticket evidence from a turn."""
    raw_tools = turn.get("tool_name") or turn.get("tools") or []
    if isinstance(raw_tools, str):
        tool_list = [t.strip() for t in raw_tools.split(",") if t.strip()]
    elif isinstance(raw_tools, (list, tuple)):
        tool_list = [str(t).strip() for t in raw_tools if str(t).strip()]
    else:
        tool_list = []
    dedup_tools: List[str] = []
    for t in tool_list:
        if t not in dedup_tools:
            dedup_tools.append(t)

    raw_results = turn.get("result") or turn.get("tool_results") or []
    if isinstance(raw_results, dict):
        result_list = [raw_results]
    elif isinstance(raw_results, (list, tuple)):
        result_list = list(raw_results)
    else:
        result_list = []

    violation_bits: List[str] = []
    findings_summary = " ".join(str(turn.get("findings_summary") or turn.get("violations") or "").split()).strip()
    if findings_summary:
        violation_bits.append(findings_summary)

    tool_bits: List[str] = []
    for res in result_list:
        if not isinstance(res, dict):
            txt = " ".join(str(res or "").split()).strip()
            if txt:
                tool_bits.append(txt[:140])
            continue

        # Ticket / violation remediation record (auto_propose_ticket / raise_ticket)
        if any(k in res for k in ("ticket_id", "code")) and ("title" in res or "status" in res):
            code = str(res.get("code") or res.get("ticket_id") or "").strip()
            title = str(res.get("title") or "Ticket").strip()
            status = str(res.get("status") or "").strip()
            priority = str(res.get("priority") or "").strip()
            meta = ", ".join(b for b in (status, f"priority={priority}" if priority else "") if b)
            ticket_desc = f"Ticket {code}: {title}" if code else title
            if meta:
                ticket_desc += f" ({meta})"
            if ticket_desc not in violation_bits:
                violation_bits.append(ticket_desc)
            continue

        # Database query result (skip raw SQL, keep counts and key row values)
        if "rows" in res and isinstance(res.get("rows"), list):
            rows = res["rows"]
            preview_items: List[str] = []
            for row in rows[:3]:
                if isinstance(row, dict):
                    vals = [
                        f"{k}={v}"
                        for k, v in list(row.items())[:3]
                        if v is not None and k not in ("sql", "embedding", "embeddings")
                    ]
                    if vals:
                        preview_items.append(", ".join(vals))
            summary_db = f"db_rows={len(rows)}"
            if preview_items:
                summary_db += f" [{'; '.join(preview_items)}]"
            tool_bits.append(summary_db[:180])
            continue

        # Policy search result
        if "results" in res and isinstance(res.get("results"), list) and ("found" in res or "count" in res):
            cnt = res.get("count", len(res["results"]))
            secs = [
                str(r.get("section") or r.get("source_file") or "").strip()
                for r in res["results"][:3]
                if isinstance(r, dict) and (r.get("section") or r.get("source_file"))
            ]
            sec_str = f" ({'; '.join(secs)})" if secs else ""
            tool_bits.append(f"policy_hits={cnt}{sec_str}"[:160])
            continue

        # CV detection tool result
        if any(k in res for k in ("total_detections", "violations_detected", "obstacle_detected")):
            td = res.get("total_detections")
            vd = res.get("violations_detected")
            od = res.get("obstacle_detected")
            cv_parts: List[str] = []
            if td is not None:
                cv_parts.append(f"cv_objects={td}")
            if vd:
                cv_parts.append(f"cv_violations={vd}")
            if od is True:
                cv_parts.append("obstacle_detected=true")
            if cv_parts:
                tool_bits.append(", ".join(cv_parts))
            continue

        # Generic dict result
        compact_pairs = [
            f"{k}={v}"
            for k, v in list(res.items())[:4]
            if v is not None and k not in ("sql", "embedding", "embeddings")
        ]
        if compact_pairs:
            tool_bits.append(", ".join(compact_pairs)[:150])

    safety_action = " ".join(str(turn.get("safety_action") or "").split()).strip()
    risk_low = str(turn.get("risk_level") or turn.get("risk") or "low").strip().lower()
    if safety_action and (violation_bits or risk_low in ("medium", "high", "critical")):
        if safety_action not in violation_bits:
            violation_bits.append(f"Action: {safety_action}")

    rag_txt = _format_citations_brief(turn.get("citations"), max_chars=max_chars)
    if not rag_txt and turn.get("rag_used"):
        score_val = turn.get("confidence_score")
        if score_val is not None:
            try:
                rag_txt = f"rag_used=true (score={float(score_val):.2f})"
            except (TypeError, ValueError):
                rag_txt = "rag_used=true"
        else:
            rag_txt = "rag_used=true"

    return {
        "tools": ", ".join(dedup_tools)[:max_chars] if dedup_tools else "",
        "violations": "; ".join(violation_bits)[:max_chars] if violation_bits else "",
        "rag": rag_txt[:max_chars] if rag_txt else "",
        "tool_findings": "; ".join(tool_bits)[:max_chars] if tool_bits else "",
    }


def format_session_turns_toon(
    turns: Sequence[Dict[str, Any]],
    *,
    session_title: Optional[str] = None,
    site_name: Optional[str] = None,
    prior_session_summary: Optional[str] = None,
    max_turns: int = 25,
    max_field_chars: int = 360,
) -> str:
    """Encode session turns into compact TOON payload for token-efficient summarization."""
    trimmed = list(turns)[-max_turns:] if turns else []
    payload: Dict[str, Any] = {}
    if session_title:
        payload["session_title"] = session_title[:120]
    if site_name:
        payload["site"] = site_name[:120]
    if prior_session_summary:
        payload["previous_session_summary"] = " ".join(prior_session_summary.split())[:360]

    encoded_turns: List[Dict[str, Any]] = []
    asst_limit = max(max_field_chars, 500)
    for idx, turn in enumerate(trimmed, start=1):
        user_msg = " ".join(str(turn.get("user_message") or turn.get("user") or "").split())
        asst_msg = _clean_assistant_snippet(
            turn.get("assistant_response") or turn.get("assistant") or "",
            max_chars=asst_limit,
        )
        det_sum = " ".join(str(turn.get("detection_summary") or turn.get("detections") or "").split())
        ev = _extract_turn_evidence(turn, max_chars=max_field_chars)
        item: Dict[str, Any] = {
            "turn": idx,
            "route": str(turn.get("route") or "general")[:32],
            "risk": str(turn.get("risk_level") or turn.get("risk") or "low")[:24],
            "user": user_msg[:max_field_chars],
            "assistant": asst_msg,
        }
        if ev["tools"]:
            item["tools"] = ev["tools"]
        if det_sum:
            item["detections"] = det_sum[:max_field_chars]
        if ev["violations"]:
            item["violations"] = ev["violations"]
        if ev["rag"]:
            item["rag"] = ev["rag"]
        if ev["tool_findings"]:
            item["tool_findings"] = ev["tool_findings"]
        encoded_turns.append(item)
    payload["turns"] = encoded_turns
    return encode_toon(payload)


SHORT_TERM_SUMMARY_PREFIX = "The user has discussed about "
LONG_TERM_SUMMARY_PREFIX = "In previous Session the user has discussed about "


_SUMMARY_SECTION_HEADINGS = (
    "session summary",
    "long-term user summary",
    "long term user summary",
    "user long-term memory",
    "user goals",
    "user goal",
    "user interaction",
    "user questions",
    "user question",
    "user queries",
    "user query",
    "user's core interests",
    "assistant offerings",
    "site & image context",
    "site context & findings",
    "site context",
    "site mentioned",
    "sites",
    "findings",
    "media file",
    "decisions",
    "policy citations",
    "unresolved questions",
    "safety risks",
    "element",
    "details",
    "item",
    "detail",
)


def _sanitize_summary_prose(text: str) -> str:
    """Strip Markdown tables, bold labels, headings, and bullets into one clean paragraph."""
    raw = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    raw = re.sub(r"<br\s*/?>", " ", raw, flags=re.IGNORECASE)
    # Remove markdown table separator lines like |---|---| or | :--- | :--- |
    raw = re.sub(r"\|[\s:\-\|]+\|", " ", raw)
    # Remove markdown table header patterns like | Element | Details | or | Item | Detail(s) |
    raw = re.sub(r"\|\s*(?:Element|Item)\s*\|\s*Details?\s*\|", " ", raw, flags=re.IGNORECASE)
    # Strip markdown links [label](url) -> label
    raw = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", raw)
    # Remove bold/italic/code markers while preserving underscores inside filenames/identifiers
    raw = re.sub(r"[*`]+", "", raw)
    raw = re.sub(r"(?<!\w)_+|_+(?!\w)", "", raw)
    # Strip markdown heading prefixes & leading bullet markers across lines
    cleaned_lines: List[str] = []
    for line in raw.split("\n"):
        ln = line.strip()
        if not ln:
            continue
        ln = re.sub(r"^#{1,6}\s*", "", ln)
        ln = re.sub(r"^[\-\*•]+\s*", "", ln)
        ln = re.sub(r"^\|\s*|\s*\|$", "", ln)
        ln = ln.replace("|", " ")
        ln = re.sub(r"\s{2,}", " ", ln).strip()
        if not ln or set(ln) <= {"-", ":", "|", " "}:
            continue
        cleaned_lines.append(ln)
    joined = " ".join(cleaned_lines)
    # Strip robotic section heading labels (e.g. "User Goals - ", "Findings:", "Session Summary (TOON-style)")
    joined = re.sub(
        r"\b(?:Session Summary|Long[-\s]*Term User Summary)(?:\s*\([^)]*\)|\s*[–—\-:]\s*SiteSense(?:\s+Operations\s+Chat)?)?\b\s*[:\-–—]?\s*",
        " ",
        joined,
        flags=re.IGNORECASE,
    )
    heading_alt = "|".join(re.escape(h) for h in _SUMMARY_SECTION_HEADINGS)
    joined = re.sub(
        rf"(?:(?<=^)|(?<=[\.\!\?\s]))(?:{heading_alt})\s*(?:[:\-–—]+|\s+-\s+)\s*",
        " ",
        joined,
        flags=re.IGNORECASE,
    )
    # Tidy numbered list markers inside inline text ("1. ... 2. ...") and repeated punctuation
    joined = re.sub(r"\s+•\s+", " ", joined)
    joined = re.sub(r"\s{2,}", " ", joined).strip()
    joined = re.sub(r"([.!?])\s*[.!?]+", r"\1", joined)
    return joined


def _ensure_summary_prefix(
    text: str,
    prefix: str,
    redundant_starts: Sequence[str],
    default_body: str,
) -> str:
    cleaned = _sanitize_summary_prose(text)
    if not cleaned:
        return f"{prefix}{default_body}"

    lowered = cleaned.lower()
    for label in ("summary:", "short-term summary:", "short term summary:", "long-term summary:", "long term summary:"):
        if lowered.startswith(label):
            cleaned = cleaned[len(label) :].strip(" :-,")
            lowered = cleaned.lower()
            break

    candidates = [prefix.strip().lower(), *[s.strip().lower() for s in redundant_starts]]
    for candidate in sorted(set(candidates), key=len, reverse=True):
        if candidate and lowered.startswith(candidate):
            remainder = cleaned[len(candidate) :].lstrip(" :-,–—")
            if remainder:
                # Re-strip redundant heading if LLM wrote "The user has discussed about **User Goals** - ..."
                remainder = _sanitize_summary_prose(remainder)
                if not remainder:
                    return f"{prefix}{default_body}"
                return f"{prefix}{remainder}"
            return f"{prefix}{default_body}"

    return f"{prefix}{cleaned}"


def ensure_short_term_summary_prefix(text: str) -> str:
    """Ensure a short-term session summary always starts with 'The user has discussed about '."""
    return _ensure_summary_prefix(
        text,
        SHORT_TERM_SUMMARY_PREFIX,
        (
            "the user has discussed about",
            "the user discussed about",
            "the user has discussed",
            "the user discussed",
            "user has discussed about",
            "user discussed about",
        ),
        "starting this session (no conversation turns recorded yet).",
    )


def ensure_long_term_summary_prefix(text: str) -> str:
    """Ensure a long-term user summary always starts with 'In previous Session the user has discussed about '."""
    return _ensure_summary_prefix(
        text,
        LONG_TERM_SUMMARY_PREFIX,
        (
            "in previous session the user has discussed about",
            "in previous sessions the user has discussed about",
            "in previous session, the user has discussed about",
            "in previous sessions, the user has discussed about",
            "in previous session the user has discussd about",
            "in previous session the user discussed about",
            "in previous session the user has discussed",
            "the user has discussed about",
        ),
        "their ongoing operations and safety topics.",
    )


def _extractive_toon_summary(
    turns: Sequence[Dict[str, Any]],
    *,
    session_title: Optional[str] = None,
    prior_session_summary: Optional[str] = None,
) -> str:
    def _clip_clean_piece(val: str, lim: int) -> str:
        s = val.strip(" .")
        if len(s) <= lim:
            return s
        cut = s[:lim].rsplit(" ", 1)[0].rstrip(" ,;:-")
        return cut if cut else s[:lim]

    sentences: List[str] = []
    if session_title:
        title_clean = " ".join(str(session_title).split()).strip(" .:-")
        if title_clean:
            sentences.append(f"{title_clean}.")

    for turn in list(turns)[-6:]:
        uq = _clip_clean_piece(_sanitize_summary_prose(str(turn.get("user_message") or turn.get("user") or "")), 140)
        ar = _clean_assistant_snippet(
            turn.get("assistant_response") or turn.get("assistant") or "",
            max_chars=240,
        ).rstrip(" .")
        ds = _clip_clean_piece(_sanitize_summary_prose(str(turn.get("detection_summary") or turn.get("detections") or "")), 200)
        ev = _extract_turn_evidence(turn, max_chars=300)

        parts_t: List[str] = []
        if uq:
            parts_t.append(f'asking "{uq}"' if "?" in uq else uq)
        if ds:
            parts_t.append(ds)
        if ev["violations"]:
            parts_t.append(_clip_clean_piece(ev["violations"], 260))
        if ev["rag"]:
            parts_t.append(f"referencing {_clip_clean_piece(ev['rag'], 180)}")
        if ev["tool_findings"]:
            parts_t.append(_clip_clean_piece(ev["tool_findings"], 220))
        if ar:
            parts_t.append(f"with the assistant noting {ar}" if uq else ar)
        if parts_t:
            sentences.append(", ".join(parts_t) + ".")

    if not sentences:
        body = "starting this session with no conversation turns recorded yet."
    else:
        body = " ".join(sentences)

    if prior_session_summary:
        carry = _sanitize_summary_prose(prior_session_summary)[:200].rstrip(" .")
        if carry:
            body = f"{body} Earlier carry-over context noted {carry}."

    return ensure_short_term_summary_prefix(body)


def summarize_session_with_toon(
    turns: Sequence[Dict[str, Any]],
    *,
    session_title: Optional[str] = None,
    site_name: Optional[str] = None,
    prior_session_summary: Optional[str] = None,
    groq_api_key: Optional[str] = None,
    model: Optional[str] = None,
    use_llm: bool = True,
) -> Dict[str, Any]:
    """Encode turns using TOON and produce a crisp short-term session summary."""
    toon_text = format_session_turns_toon(
        turns,
        session_title=session_title,
        site_name=site_name,
        prior_session_summary=prior_session_summary,
    )
    if not turns:
        summary_text = _extractive_toon_summary(
            turns,
            session_title=session_title,
            prior_session_summary=prior_session_summary,
        )
        return {
            "success": True,
            "toon": toon_text,
            "summary": summary_text,
            "turn_count": 0,
            "method": "toon_extractive",
        }

    api_key = groq_api_key if groq_api_key is not None else os.getenv("GROQ_API_KEY")
    if use_llm and not os.getenv("PYTEST_CURRENT_TEST"):
        try:
            from genai.llm_client import build_llm_targets, call_chat_completion

            chosen_model = model or os.getenv("GROQ_MODEL") or "openai/gpt-oss-20b"
            targets = build_llm_targets(
                groq_api_key=api_key or "",
                groq_models=[chosen_model, "openai/gpt-oss-20b", "openai/gpt-oss-120b"],
                include_groq=bool(api_key) and not is_groq_rate_limited(),
                timeout=30.0,
            )
            if targets:
                resp, target = call_chat_completion(
                    targets,
                    temperature=0.2,
                    max_tokens=1000,
                    messages=[
                        {
                            "role": "system",
                            "content": (
                                "You are writing a short-term session memory for SiteSense from compact TOON conversation turns. "
                                "Write ONE cohesive plain-text paragraph of 2 to 5 complete natural sentences ending with proper punctuation. "
                                "STRICTLY DO NOT use Markdown tables, pipes, bold text, headings, bullet points, or section labels "
                                "(no 'User Goals', 'Sites', 'Findings', 'Decisions', or 'Element | Details'). "
                                "Start immediately with the exact words 'The user has discussed about ' and seamlessly capture ALL key parts "
                                "that occurred across the session: what the user asked or uploaded, computer-vision detections (when present), "
                                "violations/findings/remediation tickets proposed or submitted, RAG policy citations, database query outcomes, "
                                "risk level and safety actions, pending follow-ups, and communication tone so a future assistant understands "
                                "the entire session at a glance. Do not invent facts."
                            ),
                        },
                        {
                            "role": "user",
                            "content": f"Summarize this session represented in TOON format:\n\n{toon_text}",
                        },
                    ],
                )
                llm_summary = (resp.choices[0].message.content or "").strip()
                if llm_summary:
                    return {
                        "success": True,
                        "toon": toon_text,
                        "summary": ensure_short_term_summary_prefix(llm_summary),
                        "turn_count": len(turns),
                        "method": f"toon_llm_{target.provider}",
                    }
        except Exception as exc:
            if is_rate_limit_error(exc):
                mark_groq_rate_limited(exc)

    return {
        "success": True,
        "toon": toon_text,
        "summary": _extractive_toon_summary(
            turns,
            session_title=session_title,
            prior_session_summary=prior_session_summary,
        ),
        "turn_count": len(turns),
        "method": "toon_extractive",
    }
