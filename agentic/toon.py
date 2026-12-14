"""TOON (Token-Oriented Object Notation) encoder and session summary helpers."""

from __future__ import annotations

import os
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
        encoded_turns.append(
            {
                "turn": idx,
                "route": str(turn.get("route") or "general")[:32],
                "risk": str(turn.get("risk_level") or turn.get("risk") or "low")[:24],
                "user": user_msg[:max_field_chars],
                "assistant": asst_msg[:max_field_chars],
            }
        )
    payload["turns"] = encoded_turns
    return encode_toon(payload)


def _extractive_toon_summary(
    turns: Sequence[Dict[str, Any]],
    *,
    session_title: Optional[str] = None,
    prior_session_summary: Optional[str] = None,
) -> str:
    parts: List[str] = []
    if session_title:
        parts.append(f"Session: {session_title}")
    if prior_session_summary:
        parts.append(f"Carry-over context: {' '.join(prior_session_summary.split())[:220]}")
    for idx, turn in enumerate(list(turns)[-6:], start=1):
        uq = " ".join(str(turn.get("user_message") or turn.get("user") or "").split())[:140]
        ar = " ".join(str(turn.get("assistant_response") or turn.get("assistant") or "").split())[:180]
        if uq or ar:
            parts.append(f"{idx}. User asked: {uq} -> Assistant: {ar}")
    if not parts:
        return "No conversation turns recorded yet."
    return " | ".join(parts)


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
                            "You are summarizing a SiteSense operations chat from compact TOON notation. "
                            "Write a clear, concise session summary covering user questions, site context, "
                            "findings, policy citations, decisions, risks, and pending follow-ups. "
                            "Note the user's preferred communication style briefly if evident. Do not invent facts."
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
                    "summary": llm_summary,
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
