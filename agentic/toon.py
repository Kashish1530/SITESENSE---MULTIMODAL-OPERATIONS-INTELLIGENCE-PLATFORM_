"""TOON (Token-Oriented Object Notation) encoder and session summary helpers."""

from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Optional, Sequence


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


def format_session_turns_toon(
    turns: Sequence[Dict[str, Any]],
    *,
    session_title: Optional[str] = None,
    site_name: Optional[str] = None,
    prior_session_summary: Optional[str] = None,
    max_turns: int = 20,
    max_field_chars: int = 260,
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
    for idx, turn in enumerate(trimmed, start=1):
        user_msg = " ".join(str(turn.get("user_message") or turn.get("user") or "").split())
        asst_msg = " ".join(
            str(turn.get("assistant_response") or turn.get("assistant") or "").split()
        )
        det_sum = " ".join(str(turn.get("detection_summary") or turn.get("detections") or "").split())
        item: Dict[str, Any] = {
            "turn": idx,
            "route": str(turn.get("route") or "general")[:32],
            "risk": str(turn.get("risk_level") or turn.get("risk") or "low")[:24],
            "user": user_msg[:max_field_chars],
            "assistant": asst_msg[:max_field_chars],
        }
        if det_sum:
            item["detections"] = det_sum[:max_field_chars]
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
    # Remove bold/italic/code markers while preserving contents
    raw = re.sub(r"[*_`]+", "", raw)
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
    sentences: List[str] = []
    if session_title:
        title_clean = " ".join(str(session_title).split()).strip(" .:-")
        if title_clean:
            sentences.append(f"{title_clean}.")

    for turn in list(turns)[-6:]:
        uq = _sanitize_summary_prose(str(turn.get("user_message") or turn.get("user") or ""))[:140].rstrip(" .")
        ar = _sanitize_summary_prose(str(turn.get("assistant_response") or turn.get("assistant") or ""))[:180].rstrip(" .")
        ds = _sanitize_summary_prose(str(turn.get("detection_summary") or turn.get("detections") or ""))[:180].rstrip(" .")

        parts_t: List[str] = []
        if uq:
            parts_t.append(f'asking "{uq}"' if "?" in uq else uq)
        if ds:
            parts_t.append(ds)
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
    if api_key and not os.getenv("PYTEST_CURRENT_TEST"):
        try:
            from groq import Groq

            chosen_model = model or os.getenv("GROQ_MODEL") or "openai/gpt-oss-20b"
            client = Groq(api_key=api_key, timeout=30, max_retries=1)
            resp = client.chat.completions.create(
                model=chosen_model,
                temperature=0.2,
                max_tokens=450,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "You are writing a short-term session memory for SiteSense from compact TOON conversation turns. "
                            "Write ONE cohesive plain-text paragraph of 2 to 4 natural sentences. "
                            "STRICTLY DO NOT use Markdown tables, pipes, bold text, headings, bullet points, or section labels "
                            "(no 'User Goals', 'Sites', 'Findings', 'Decisions', or 'Element | Details'). "
                            "Start immediately with the exact words 'The user has discussed about ' and seamlessly summarize "
                            "what the user asked or uploaded, key site context, visual detections (when present), findings, "
                            "policy citations, risks, pending follow-ups, and communication tone so a future assistant "
                            "understands the session at a glance. Do not invent facts."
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
                    "method": "toon_llm",
                }
        except Exception:
            pass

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
