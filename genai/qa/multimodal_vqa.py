"""
SITESENSE - Multimodal Visual Question Answering (Feature 3.6)

Accepts an image together with a natural-language question, encodes both for a
vision-capable model (Gemini Vision, OpenAI Vision, Groq Vision, or local Ollama
vision; with local CV/PIL fallback), optionally combines visual understanding
with retrieved policy clauses, and returns a grounded answer referencing both
what is shown in the photograph and the relevant governing policy clause(s).
"""

import base64
import io
import json
import os
from pathlib import Path
import sys
from typing import Any, Callable, Dict, List, Optional, Tuple
import urllib.error
import urllib.request

from PIL import Image, ImageStat

_BACKEND_DIR = str(Path(__file__).resolve().parents[2] / "backend")
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from app.config.settings import get_settings as _get_settings
from agentic.tracing_bridge import trace_span


def _infer_verdict(answer_text: str, visual_detections: List[Dict[str, Any]], has_policies: bool) -> str:
    low = (answer_text or "").lower()
    if any(w in low for w in ("violation", "not acceptable", "unacceptable", "fail", "prohibited", "non-compliant", "blocked")):
        return "VIOLATION"
    if any(w in low for w in ("acceptable", "compliant", "pass", "allowed", "within policy")):
        return "ACCEPTABLE"
    if not has_policies:
        return "INFO"
    return "ACCEPTABLE" if visual_detections else "INFO"


class MultimodalVQA:
    """Grounded multimodal visual question answering over images + safety policy."""

    def __init__(self, timeout: Optional[int] = None):
        s = _get_settings()
        self.timeout = s.VLM_REQUEST_TIMEOUT if timeout is None else int(timeout)

    @staticmethod
    def encode_image(
        image_path: Optional[str | Path] = None,
        image_bytes: Optional[bytes] = None,
        image_base64: Optional[str] = None,
    ) -> Tuple[str, str, Dict[str, Any]]:
        """Load raw image bytes, compute visual statistics, and return (b64, mime_type, metadata)."""
        raw_bytes: Optional[bytes] = image_bytes
        if raw_bytes is None and image_path is not None:
            p = Path(image_path)
            if not p.exists():
                raise FileNotFoundError(f"Image file not found: {p}")
            raw_bytes = p.read_bytes()
        elif raw_bytes is None and image_base64:
            clean_b64 = image_base64.split(",", 1)[1] if "," in image_base64 else image_base64
            raw_bytes = base64.b64decode(clean_b64)

        if not raw_bytes:
            raise ValueError("An image (image_path, image_bytes, or image_base64) is required for VQA.")

        img = Image.open(io.BytesIO(raw_bytes))
        fmt = (img.format or "JPEG").upper()
        mime_map = {
            "JPEG": "image/jpeg",
            "JPG": "image/jpeg",
            "PNG": "image/png",
            "WEBP": "image/webp",
            "BMP": "image/bmp",
        }
        mime_type = mime_map.get(fmt, "image/jpeg")
        width, height = img.size

        rgb = img.convert("RGB")
        stat = ImageStat.Stat(rgb)
        r_mean, g_mean, b_mean = stat.mean
        lum = 0.299 * r_mean + 0.587 * g_mean + 0.114 * b_mean

        if r_mean > g_mean + 45 and r_mean > b_mean + 45:
            color_tone = "red/orange hazard-accented"
        elif g_mean > r_mean + 35 and g_mean > b_mean + 25:
            color_tone = "green-toned"
        elif lum < 60:
            color_tone = "low-light/dark"
        elif lum > 205:
            color_tone = "brightly lit"
        else:
            color_tone = "neutral industrial lighting"

        visual_summary = f"{width}x{height}px {fmt} image ({color_tone}, brightness {lum:.0f}/255)"
        b64_str = base64.b64encode(raw_bytes).decode("ascii")
        meta = {
            "width": width,
            "height": height,
            "format": fmt,
            "mime_type": mime_type,
            "mean_brightness": round(lum, 1),
            "color_tone": color_tone,
            "visual_summary": visual_summary,
        }
        return b64_str, mime_type, meta

    @staticmethod
    def _retrieve_policy_clauses(
        question: str,
        visual_detections: List[Dict[str, Any]],
        ocr_text: Optional[str] = None,
        top_k: Optional[int] = None,
        tool_context: Optional[Any] = None,
    ) -> List[Dict[str, Any]]:
        """Retrieve relevant policy clauses using the question plus visual evidence terms."""
        s = _get_settings()
        limit = top_k or s.RETRIEVAL_TOP_K
        class_terms = sorted({str(d.get("class_name", "")).replace("_", " ") for d in visual_detections if d.get("class_name")})
        combined_query = " ".join(
            part for part in [question.strip(), " ".join(class_terms), (ocr_text or "").strip()[:120]] if part
        )

        # 1. Try agentic search_policies tool (Hybrid RRF + Cross-Encoder Reranker)
        search_ran = False
        try:
            from agentic.security import get_tool_context, reset_tool_context, set_tool_context
            from agentic.tools.search_policies import search_policies

            active_ctx = tool_context if tool_context is not None else get_tool_context()
            ctx_token = set_tool_context(tool_context) if tool_context is not None else None
            try:
                res = search_policies(query=combined_query)
            finally:
                if ctx_token is not None:
                    reset_tool_context(ctx_token)
            search_ran = True
            if isinstance(res, dict) and res.get("found") and res.get("results"):
                return [
                    {
                        "source_file": item.get("source_file") or item.get("policy_document") or "Safety Policy",
                        "document_title": item.get("document_title") or item.get("source_file") or "Safety Policy",
                        "page_number": int(item.get("page_number") or 1),
                        "section_heading": item.get("section_heading") or item.get("clause_id") or "Policy Clause",
                        "summary": (item.get("summary") or item.get("excerpt") or "").strip(),
                        "rerank_score": item.get("rerank_score"),
                        "cosine_similarity": item.get("cosine_similarity"),
                        "source_type": item.get("source_type") or "policy",
                        "source_id": item.get("source_id"),
                        "file_url": item.get("file_url"),
                    }
                    for item in res["results"][:limit]
                ]
            return []
        except Exception:
            if search_ran:
                return []

        # 2. Fallback to HybridSearch directly with explicit tenant/site scope
        try:
            from agentic.security import get_tool_context
            from genai.retrieval.hybrid_search import HybridSearch
            from genai.retrieval.policy_scope import filter_authorized_chunks, scope_for_context

            active_ctx = tool_context if tool_context is not None else get_tool_context()
            scope = scope_for_context(active_ctx)
            engine = HybridSearch()
            try:
                hits = engine.search(query=combined_query, top_k=limit, **scope)
            except TypeError:
                hits = engine.search(query=combined_query, top_k=limit)
            hits = filter_authorized_chunks(
                hits,
                all_sites=scope.get("all_sites", False),
                allowed_site_ids=scope.get("allowed_site_ids"),
                require_explicit_site=scope.get("require_explicit_site", False),
                company_id=scope.get("company_id"),
                require_explicit_company=scope.get("require_explicit_company", False),
            )
            valid = [h for h in hits if float(h.get("rerank_score", 0.0)) >= s.RETRIEVAL_MIN_RERANK_SCORE]
            if valid:
                return [
                    {
                        "source_file": h.get("source_file") or h.get("document_id") or "Safety Policy",
                        "document_title": h.get("document_title") or h.get("source_file") or "Safety Policy",
                        "page_number": int(h.get("page_number") or 1),
                        "section_heading": h.get("section_heading") or f"Page {h.get('page_number', 1)}",
                        "summary": (h.get("text") or h.get("content") or "").strip()[:320],
                        "rerank_score": round(float(h["rerank_score"]), 4) if h.get("rerank_score") is not None else None,
                        "cosine_similarity": round(float(h["similarity"]), 4) if h.get("similarity") is not None else None,
                        "source_type": h.get("source_type") or "policy",
                        "source_id": h.get("document_id"),
                    }
                    for h in valid[:limit]
                ]
        except Exception:
            pass

        return []

    @staticmethod
    def _build_vqa_prompt(
        question: str,
        image_meta: Dict[str, Any],
        visual_detections: List[Dict[str, Any]],
        ocr_text: Optional[str],
        policy_clauses: List[Dict[str, Any]],
        include_policy: bool,
        obstacle_classification: Optional[Dict[str, Any]] = None,
        user_role: Optional[str] = None,
    ) -> str:
        from agentic.guardrails import sanitize_untrusted_content

        det_lines = []
        for idx, d in enumerate(visual_detections[:15], 1):
            cls_name = d.get("class_name", "object")
            conf = float(d.get("confidence", 0.0))
            zone = d.get("zone") or d.get("zone_name") or ""
            zone_txt = f" in zone '{zone}'" if zone else ""
            det_lines.append(f"- {cls_name} (conf {conf:.2f}{zone_txt})")
        if obstacle_classification and obstacle_classification.get("available"):
            det_lines.append(
                f"- [ResNet-50 Obstacle Classifier] prediction={obstacle_classification.get('predicted_class')} "
                f"(conf {float(obstacle_classification.get('confidence', 0.0)):.2f}, "
                f"probs={obstacle_classification.get('probabilities', {})})"
            )
        det_block = "\n".join(det_lines) if det_lines else "- No pre-computed bounding-box detections attached."

        safe_ocr = sanitize_untrusted_content(ocr_text.strip(), source="image_ocr") if ocr_text else ""
        ocr_block = safe_ocr if safe_ocr else "None"

        if include_policy and policy_clauses:
            clause_lines = [
                f"- [{c['source_file']}, Page {c['page_number']}] ({c['section_heading']}): {sanitize_untrusted_content(str(c['summary'] or ''), source='policy_clause')}"
                for c in policy_clauses
            ]
            policy_block = "\n".join(clause_lines)
        elif include_policy:
            policy_block = "- No governing policy clauses matched or exist in the repository."
        else:
            policy_block = "- Policy cross-check not requested."

        from genai.prompts.prompt_manager import prompt_manager

        rendered = prompt_manager.render_prompt(
            "multimodal_vqa",
            question=question.strip(),
            visual_summary=image_meta.get("visual_summary") or "",
            det_block=det_block,
            ocr_block=ocr_block,
            policy_block=policy_block,
        )
        if user_role:
            return f"{rendered}\n\n{prompt_manager.get_role_prompt(user_role)}"
        return rendered

    @staticmethod
    def _stream_gemini_vision(
        api_key: str, model: str, prompt: str, image_b64: str, mime_type: str,
        temperature: float, max_tokens: int, timeout: float,
        token_callback: Callable[[str], None],
    ) -> Optional[str]:
        """Stream Gemini Vision tokens via SSE; returns collected text or None if nothing streamed."""
        parts: List[str] = []
        try:
            url = (
                f"https://generativelanguage.googleapis.com/v1beta/models/"
                f"{model}:streamGenerateContent?key={api_key}&alt=sse"
            )
            body = json.dumps({
                "contents": [{"parts": [
                    {"text": prompt},
                    {"inline_data": {"mime_type": mime_type, "data": image_b64}},
                ]}],
                "generationConfig": {"temperature": temperature, "maxOutputTokens": max_tokens},
            }).encode("utf-8")
            req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                for raw_line in resp:
                    line = raw_line.decode("utf-8", errors="ignore").strip()
                    if not line.startswith("data:"):
                        continue
                    data = line[len("data:"):].strip()
                    if not data or data == "[DONE]":
                        continue
                    payload = json.loads(data)
                    cand_parts = (((payload.get("candidates") or [{}])[0]).get("content") or {}).get("parts") or []
                    for p in cand_parts:
                        if isinstance(p, dict) and p.get("text"):
                            parts.append(p["text"])
                            token_callback(p["text"])
        except Exception:
            pass
        text = "".join(parts).strip()
        return text or None

    @staticmethod
    def _stream_openai_vision(
        api_key: str, model: str, prompt: str, image_b64: str, mime_type: str,
        temperature: float, max_tokens: int, timeout: float,
        token_callback: Callable[[str], None],
    ) -> Optional[str]:
        """Stream OpenAI Vision tokens via SSE; returns collected text or None if nothing streamed."""
        parts: List[str] = []
        try:
            body = json.dumps({
                "model": model,
                "messages": [{"role": "user", "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": f"data:{mime_type};base64,{image_b64}"}},
                ]}],
                "temperature": temperature,
                "max_tokens": max_tokens,
                "stream": True,
            }).encode("utf-8")
            req = urllib.request.Request(
                "https://api.openai.com/v1/chat/completions",
                data=body,
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                for raw_line in resp:
                    line = raw_line.decode("utf-8", errors="ignore").strip()
                    if not line.startswith("data:"):
                        continue
                    data = line[len("data:"):].strip()
                    if not data or data == "[DONE]":
                        continue
                    payload = json.loads(data)
                    delta = (((payload.get("choices") or [{}])[0]).get("delta") or {}).get("content") or ""
                    if delta:
                        parts.append(delta)
                        token_callback(delta)
        except Exception:
            pass
        text = "".join(parts).strip()
        return text or None

    @staticmethod
    def _stream_groq_vision(
        api_key: str, model: str, prompt: str, image_b64: str, mime_type: str,
        temperature: float, max_tokens: int, timeout: float,
        token_callback: Callable[[str], None],
    ) -> Optional[str]:
        """Stream Groq Vision tokens via the SDK; returns collected text or None if nothing streamed."""
        parts: List[str] = []
        try:
            from groq import Groq

            client = Groq(api_key=api_key, timeout=timeout, max_retries=0)
            stream_resp = client.chat.completions.create(
                model=model,
                messages=[{"role": "user", "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": f"data:{mime_type};base64,{image_b64}"}},
                ]}],
                temperature=temperature,
                max_tokens=max_tokens,
                stream=True,
            )
            for chunk in stream_resp:
                if getattr(chunk, "choices", None):
                    delta = getattr(chunk.choices[0].delta, "content", None) or ""
                    if delta:
                        parts.append(delta)
                        token_callback(delta)
        except Exception:
            pass
        text = "".join(parts).strip()
        return text or None

    @staticmethod
    def _stream_ollama_vision(
        base_url: str, model: str, prompt: str, image_b64: str, timeout: float,
        token_callback: Callable[[str], None],
    ) -> Optional[str]:
        """Stream Ollama Vision tokens (NDJSON); returns collected text or None if nothing streamed."""
        parts: List[str] = []
        try:
            body = json.dumps({
                "model": model, "prompt": prompt, "images": [image_b64], "stream": True,
            }).encode("utf-8")
            req = urllib.request.Request(
                f"{base_url.rstrip('/')}/api/generate",
                data=body, headers={"Content-Type": "application/json"}, method="POST",
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                for raw_line in resp:
                    line = raw_line.decode("utf-8", errors="ignore").strip()
                    if not line:
                        continue
                    payload = json.loads(line)
                    fragment = str(payload.get("response") or "")
                    if fragment:
                        parts.append(fragment)
                        token_callback(fragment)
                    if payload.get("done"):
                        break
        except Exception:
            pass
        text = "".join(parts).strip()
        return text or None

    def _call_vision_model(
        self,
        prompt: str,
        image_b64: str,
        mime_type: str,
        vlm_fn: Optional[Callable[[str, str, str], str]] = None,
        token_callback: Optional[Callable[[str], None]] = None,
    ) -> Tuple[Optional[str], str]:
        """Try configured vision-capable providers with actual base64 image + prompt."""
        if vlm_fn is not None:
            reply = (vlm_fn(prompt, image_b64, mime_type) or "").strip()
            if reply:
                return reply, "custom_vlm"

        s = _get_settings()

        # Test isolation: never call live cloud/local vision models from .env keys
        # during pytest (non-deterministic + burns free quota). Opt in with
        # SITESENSE_ALLOW_LIVE_LLM_IN_TESTS=1; injected vlm_fn above still works.
        if os.getenv("PYTEST_CURRENT_TEST") and os.getenv("SITESENSE_ALLOW_LIVE_LLM_IN_TESTS") != "1":
            return None, "local_cv_policy_fallback"

        # 1. Google Gemini Vision (if GEMINI_API_KEY configured)
        gemini_key = s.GEMINI_API_KEY or os.getenv("GEMINI_API_KEY")
        if gemini_key and token_callback is not None:
            streamed = self._stream_gemini_vision(
                gemini_key, s.GEMINI_VLM_MODEL, prompt, image_b64, mime_type,
                s.QA_TEMPERATURE, s.QA_MAX_TOKENS, self.timeout, token_callback,
            )
            if streamed:
                return streamed, "gemini_vision"
        if gemini_key:
            try:
                with trace_span(
                    "model",
                    f"model.gemini.{s.GEMINI_VLM_MODEL}",
                    {"provider": "gemini_vision"},
                ):
                    url = (
                        f"https://generativelanguage.googleapis.com/v1beta/models/"
                        f"{s.GEMINI_VLM_MODEL}:generateContent?key={gemini_key}"
                    )
                    body = json.dumps(
                        {
                            "contents": [
                                {
                                    "parts": [
                                        {"text": prompt},
                                        {"inline_data": {"mime_type": mime_type, "data": image_b64}},
                                    ]
                                }
                            ],
                            "generationConfig": {"temperature": s.QA_TEMPERATURE, "maxOutputTokens": s.QA_MAX_TOKENS},
                        }
                    ).encode("utf-8")
                    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
                    with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                        payload = json.loads(resp.read().decode("utf-8"))
                    parts = (((payload.get("candidates") or [{}])[0]).get("content") or {}).get("parts") or []
                    text_out = "\n".join(p.get("text", "") for p in parts if isinstance(p, dict)).strip()
                    if text_out:
                        return text_out, "gemini_vision"
            except Exception:
                pass

        # 2. OpenAI Vision (if OPENAI_API_KEY configured)
        openai_key = s.OPENAI_API_KEY or os.getenv("OPENAI_API_KEY")
        if openai_key and token_callback is not None:
            streamed = self._stream_openai_vision(
                openai_key, s.OPENAI_VLM_MODEL, prompt, image_b64, mime_type,
                s.QA_TEMPERATURE, s.QA_MAX_TOKENS, self.timeout, token_callback,
            )
            if streamed:
                return streamed, "openai_vision"
        if openai_key:
            try:
                body = json.dumps(
                    {
                        "model": s.OPENAI_VLM_MODEL,
                        "messages": [
                            {
                                "role": "user",
                                "content": [
                                    {"type": "text", "text": prompt},
                                    {"type": "image_url", "image_url": {"url": f"data:{mime_type};base64,{image_b64}"}},
                                ],
                            }
                        ],
                        "temperature": s.QA_TEMPERATURE,
                        "max_tokens": s.QA_MAX_TOKENS,
                    }
                ).encode("utf-8")
                req = urllib.request.Request(
                    "https://api.openai.com/v1/chat/completions",
                    data=body,
                    headers={"Content-Type": "application/json", "Authorization": f"Bearer {openai_key}"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))
                text_out = (((payload.get("choices") or [{}])[0]).get("message") or {}).get("content", "").strip()
                if text_out:
                    return text_out, "openai_vision"
            except Exception:
                pass

        # 3. Groq Vision (when GROQ_VLM_MODEL is configured)
        groq_key = s.GROQ_API_KEY or os.getenv("GROQ_API_KEY")
        groq_vlm = s.GROQ_VLM_MODEL or os.getenv("GROQ_VLM_MODEL")
        if groq_key and groq_vlm and token_callback is not None:
            streamed = self._stream_groq_vision(
                groq_key, groq_vlm, prompt, image_b64, mime_type,
                s.QA_TEMPERATURE, s.QA_MAX_TOKENS, self.timeout, token_callback,
            )
            if streamed:
                return streamed, "groq_vision"
        if groq_key and groq_vlm:
            try:
                from groq import Groq

                client = Groq(api_key=groq_key, timeout=float(self.timeout), max_retries=0)
                resp = client.chat.completions.create(
                    model=groq_vlm,
                    messages=[
                        {
                            "role": "user",
                            "content": [
                                {"type": "text", "text": prompt},
                                {"type": "image_url", "image_url": {"url": f"data:{mime_type};base64,{image_b64}"}},
                            ],
                        }
                    ],
                    temperature=s.QA_TEMPERATURE,
                    max_tokens=s.QA_MAX_TOKENS,
                )
                text_out = (resp.choices[0].message.content or "").strip()
                if text_out:
                    return text_out, "groq_vision"
            except Exception:
                pass

        # 4. Local Ollama Vision (when OLLAMA_VLM_MODEL is configured)
        ollama_vlm = s.OLLAMA_VLM_MODEL or os.getenv("OLLAMA_VLM_MODEL")
        if ollama_vlm and token_callback is not None:
            streamed = self._stream_ollama_vision(
                s.OLLAMA_BASE_URL, ollama_vlm, prompt, image_b64, self.timeout, token_callback,
            )
            if streamed:
                return streamed, "ollama_vision"
        if ollama_vlm:
            try:
                body = json.dumps(
                    {
                        "model": ollama_vlm,
                        "prompt": prompt,
                        "images": [image_b64],
                        "stream": False,
                    }
                ).encode("utf-8")
                req = urllib.request.Request(
                    f"{s.OLLAMA_BASE_URL.rstrip('/')}/api/generate",
                    data=body,
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))
                text_out = str(payload.get("response") or "").strip()
                if text_out:
                    return text_out, "ollama_vision"
            except Exception:
                pass

        return None, "local_cv_policy_fallback"

    @staticmethod
    def _synthesize_local_fallback(
        question: str,
        image_meta: Dict[str, Any],
        visual_detections: List[Dict[str, Any]],
        ocr_text: Optional[str],
        policy_clauses: List[Dict[str, Any]],
        include_policy: bool,
        obstacle_classification: Optional[Dict[str, Any]] = None,
        user_role: Optional[str] = None,
    ) -> str:
        """Synthesize grounded multimodal response referencing both image content and policy clauses."""
        if visual_detections:
            counts: Dict[str, int] = {}
            for d in visual_detections:
                cname = str(d.get("class_name") or "object")
                counts[cname] = counts.get(cname, 0) + 1
            det_str = ", ".join(f"{cnt} {name.replace('_', ' ')}" for name, cnt in counts.items())
            img_desc = f"In the submitted {image_meta.get('visual_summary')}, visual inspection identified: {det_str}."
        else:
            img_desc = f"The submitted photo ({image_meta.get('visual_summary')}) was inspected for question '{question.strip()}'."

        if obstacle_classification and obstacle_classification.get("available"):
            img_desc += (
                f" ResNet-50 obstacle classification: {obstacle_classification.get('predicted_class')} "
                f"({float(obstacle_classification.get('confidence', 0.0)):.1%} confidence)."
            )

        if ocr_text:
            img_desc += f" Visible text/signage read: \"{ocr_text.strip()[:180]}\"."

        if include_policy and policy_clauses:
            top = policy_clauses[0]
            cite_tag = f"[{top['source_file']}, Page {top['page_number']}]"
            cite_bullets = "\n".join(
                f"- **[{c['source_file']}, Page {c['page_number']}]** ({c['section_heading']}): {c['summary']}"
                for c in policy_clauses[:3]
            )
            has_hazard = any(
                d.get("class_name") in ("fire", "spill", "obstacle") for d in visual_detections
            ) or bool(
                obstacle_classification
                and obstacle_classification.get("available")
                and obstacle_classification.get("is_obstacle")
                and float(obstacle_classification.get("confidence", 0.0)) >= 0.65
            )
            verdict_line = (
                f"**Compliance Assessment (FAIL / Violation):** The observed hazards in the image violate governing rules in {cite_tag}."
                if has_hazard
                else f"**Compliance Assessment:** Based on the visual evidence shown and governing clause {cite_tag} ({top['section_heading']}), verify physical clearance/PPE criteria against the cited requirements."
            )
            return (
                f"### Image Observation\n\n{img_desc}\n\n"
                f"### Policy Assessment\n\n{verdict_line}\n\n"
                f"### Policy Citations\n\n{cite_bullets}"
            )

        if include_policy:
            return (
                f"### Image Observation\n\n{img_desc}\n\n"
                "### Policy Assessment\n\n"
                "No matching policy clause was found in the SiteSense knowledge base for this image query."
            )

        return f"### Image Observation\n\n{img_desc}"

    def answer_image_question(
        self,
        question: str,
        image_path: Optional[str | Path] = None,
        image_bytes: Optional[bytes] = None,
        image_base64: Optional[str] = None,
        include_policy: bool = True,
        top_k: Optional[int] = None,
        visual_detections: Optional[List[Dict[str, Any]]] = None,
        obstacle_classification: Optional[Dict[str, Any]] = None,
        ocr_text: Optional[str] = None,
        policy_clauses: Optional[List[Dict[str, Any]]] = None,
        vlm_fn: Optional[Callable[[str, str, str], str]] = None,
        tool_context: Optional[Any] = None,
        token_callback: Optional[Callable[[str], None]] = None,
        user_role: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Answer a visual question about an image, optionally combining retrieved policy text."""
        if not question or not question.strip():
            raise ValueError("Question cannot be empty.")

        from agentic.guardrails import (
            check_input_guardrail,
            scan_untrusted_content,
            validate_output_guardrail,
        )

        is_safe_q, guard_reason = check_input_guardrail(question)
        if not is_safe_q:
            blocked_msg = f"Request blocked by safety guardrails: {guard_reason}"
            return {
                "question": question,
                "answer": blocked_msg,
                "vlm_used": False,
                "vision_provider": "guardrail_blocked",
                "compliance_verdict": "BLOCKED",
                "image_metadata": {},
                "visual_detections": [],
                "policy_citations": [],
            }

        safe_ocr_text = None
        if ocr_text:
            _, _, safe_ocr_text = scan_untrusted_content(ocr_text, source="image_ocr")

        image_b64, mime_type, image_meta = self.encode_image(
            image_path=image_path,
            image_bytes=image_bytes,
            image_base64=image_base64,
        )
        detections = list(visual_detections or [])

        if include_policy and policy_clauses is None:
            clauses = self._retrieve_policy_clauses(
                question=question,
                visual_detections=detections,
                ocr_text=safe_ocr_text,
                top_k=top_k,
                tool_context=tool_context,
            )
        else:
            clauses = list(policy_clauses or [])

        resolved_role = user_role or (getattr(tool_context, "role", None) if tool_context is not None else None)
        prompt = self._build_vqa_prompt(
            question=question,
            image_meta=image_meta,
            visual_detections=detections,
            ocr_text=safe_ocr_text,
            policy_clauses=clauses,
            include_policy=include_policy,
            obstacle_classification=obstacle_classification,
            user_role=resolved_role,
        )

        vlm_answer, provider = self._call_vision_model(
            prompt=prompt,
            image_b64=image_b64,
            mime_type=mime_type,
            vlm_fn=vlm_fn,
            token_callback=token_callback,
        )
        vlm_used = vlm_answer is not None

        if not vlm_answer:
            vlm_answer = self._synthesize_local_fallback(
                question=question,
                image_meta=image_meta,
                visual_detections=detections,
                ocr_text=safe_ocr_text,
                policy_clauses=clauses,
                include_policy=include_policy,
                obstacle_classification=obstacle_classification,
            )

        _, _, vlm_answer = validate_output_guardrail(vlm_answer)
        verdict = _infer_verdict(vlm_answer, detections, has_policies=bool(clauses))
        return {
            "question": question,
            "answer": vlm_answer,
            "vlm_used": vlm_used,
            "vision_provider": provider,
            "compliance_verdict": verdict,
            "image_metadata": image_meta,
            "visual_detections": detections,
            "obstacle_classification": obstacle_classification,
            "policy_citations": clauses,
        }
