"""
SITESENSE - Structured Document Extraction Engine (Features 3.4 & 3.5)
Extracts 12 validated typed fields from delivery notes, permits, and invoices
(plus inspection checklists and bills of lading).
Enforces Pydantic schema validation (dates as `datetime.date`, amounts as `Decimal`,
fixed value sets as `Enum`s), retry on validation failure, confidence scoring,
and human review routing for low-confidence fields (<0.85).
"""

from datetime import date as DateType, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from enum import Enum
import json
import os
from pathlib import Path
import re
import sys
import time
from typing import Any, Callable, Dict, List, Optional
import uuid

from dotenv import load_dotenv
from groq import Groq
from pydantic import BaseModel, Field, ValidationError, field_validator
import psycopg2
from psycopg2.extras import RealDictCursor

# Load environment & centralized Settings
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
load_dotenv(PROJECT_ROOT / ".env")
_BACKEND_DIR = str(PROJECT_ROOT / "backend")
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from app.config.settings import get_settings as _get_settings
from agentic.tracing_bridge import trace_span


class DocumentType(str, Enum):
    DELIVERY_NOTE = "delivery_note"
    WORK_PERMIT = "work_permit"
    INVOICE = "invoice"
    INSPECTION_CHECKLIST = "inspection_checklist"
    BILL_OF_LADING = "bill_of_lading"


class HazardClass(str, Enum):
    NONE = "none"
    FLAMMABLE = "flammable"
    CORROSIVE = "corrosive"
    HEAVY_MACHINERY = "heavy_machinery"
    WORKING_AT_HEIGHT = "working_at_height"


class DocumentStatus(str, Enum):
    APPROVED = "approved"
    PENDING = "pending"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class CurrencyEnum(str, Enum):
    USD = "USD"
    EUR = "EUR"
    GBP = "GBP"
    INR = "INR"


class FieldExtraction(BaseModel):
    value: Any
    confidence: float = Field(ge=0.0, le=1.0)
    needs_review: bool = False


def _normalize_enum_str(value: Any, upper: bool = False) -> Any:
    if isinstance(value, Enum):
        return value
    if isinstance(value, str):
        cleaned = value.strip().replace("-", "_").replace(" ", "_")
        return cleaned.upper() if upper else cleaned.lower()
    return value


class DocumentExtractionSchema(BaseModel):
    """12 Validated typed fields (dates as date, amounts as Decimal, fixed sets as Enum)."""

    document_type: DocumentType
    document_number: str = Field(min_length=3, max_length=50)
    date: DateType
    vendor_or_issuer: str = Field(min_length=2, max_length=100)
    site_id_or_name: str = Field(min_length=2, max_length=100)
    total_amount: Optional[Decimal] = None
    currency: Optional[CurrencyEnum] = None
    status: DocumentStatus
    authorized_by: str = Field(min_length=2, max_length=100)
    items_count: int = Field(ge=0, le=10000)
    hazard_classification: HazardClass
    safety_signoff: bool

    @field_validator("document_type", "status", "hazard_classification", mode="before")
    @classmethod
    def normalize_lower_enums(cls, v: Any) -> Any:
        return _normalize_enum_str(v, upper=False)

    @field_validator("currency", mode="before")
    @classmethod
    def normalize_currency(cls, v: Any) -> Any:
        if v is None or (isinstance(v, str) and v.strip().lower() in ("", "none", "null", "n/a")):
            return None
        return _normalize_enum_str(v, upper=True)

    @field_validator("date", mode="before")
    @classmethod
    def validate_date_format(cls, v: Any) -> DateType:
        if isinstance(v, datetime):
            return v.date()
        if isinstance(v, DateType):
            return v
        if not isinstance(v, str):
            raise ValueError(f"Date '{v}' must be a date or valid date string")
        raw = v.strip()
        for fmt in (
            "%Y-%m-%d",
            "%d/%m/%Y",
            "%m/%d/%Y",
            "%d-%m-%Y",
            "%Y/%m/%d",
            "%B %d, %Y",
            "%b %d, %Y",
            "%d %B %Y",
            "%d %b %Y",
        ):
            try:
                return datetime.strptime(raw, fmt).date()
            except ValueError:
                continue
        raise ValueError(f"Date '{v}' must be parseable into YYYY-MM-DD")

    @field_validator("total_amount", mode="before")
    @classmethod
    def validate_amount(cls, v: Any) -> Optional[Decimal]:
        if v is None or (isinstance(v, str) and v.strip().lower() in ("", "none", "null", "n/a")):
            return None
        if isinstance(v, bool):
            raise ValueError("total_amount cannot be a boolean")
        try:
            if isinstance(v, str):
                cleaned = re.sub(r"[,$€£₹\s]|USD|EUR|GBP|INR", "", v.strip(), flags=re.I)
                dec = Decimal(cleaned)
            else:
                dec = Decimal(str(v))
        except (InvalidOperation, ValueError, TypeError) as exc:
            raise ValueError(f"total_amount '{v}' is not a valid decimal amount") from exc
        if dec < 0:
            raise ValueError("total_amount cannot be negative")
        return dec.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    @field_validator("safety_signoff", mode="before")
    @classmethod
    def coerce_signoff(cls, v: Any) -> bool:
        if isinstance(v, bool):
            return v
        if isinstance(v, str):
            norm = v.strip().lower()
            if norm in ("true", "yes", "pass", "passed", "cleared", "1"):
                return True
            if norm in ("false", "no", "fail", "failed", "pending", "0"):
                return False
        raise ValueError(f"safety_signoff '{v}' must be a boolean")


from genai.prompts.prompt_manager import prompt_manager

DOCUMENT_EXTRACTION_PROMPT = prompt_manager.get_prompt("document_extraction")


class DocumentExtractor:
    def __init__(self, review_threshold: Optional[float] = None):
        s = _get_settings()
        self.review_threshold = (
            s.EXTRACTION_REVIEW_THRESHOLD
            if review_threshold is None
            else float(review_threshold)
        )
        self.model_name = s.GROQ_MODEL
        self.api_key = s.GROQ_API_KEY or os.getenv("GROQ_API_KEY")
        self.temperature = s.QA_TEMPERATURE

    def _build_extraction_result(
        self,
        validated_data: DocumentExtractionSchema,
        confidences_raw: Dict[str, Any],
        attempts: int,
        validation_errors: Optional[List[str]] = None,
        media_id: Optional[str] = None,
        fallback: bool = False,
        fallback_note: Optional[str] = None,
    ) -> Dict[str, Any]:
        fields_json = validated_data.model_dump(mode="json")
        typed_fields = validated_data.model_dump(mode="python")
        if validated_data.total_amount is not None:
            fields_json["total_amount"] = float(validated_data.total_amount)

        field_results: Dict[str, Dict[str, Any]] = {}
        low_confidence_fields: List[str] = []

        _TYPE_MAP = {
            "document_type": "enum",
            "document_number": "string",
            "date": "date",
            "vendor_or_issuer": "string",
            "site_id_or_name": "string",
            "total_amount": "decimal",
            "currency": "enum",
            "status": "enum",
            "authorized_by": "string",
            "items_count": "integer",
            "hazard_classification": "enum",
            "safety_signoff": "boolean",
        }
        non_billable = validated_data.document_type in (
            DocumentType.WORK_PERMIT,
            DocumentType.INSPECTION_CHECKLIST,
        )

        default_conf = 0.88 if fallback else 0.90
        for k, v in fields_json.items():
            raw_c = confidences_raw.get(k)
            if raw_c is None:
                if v is None and k in ("total_amount", "currency") and non_billable:
                    conf = 0.91
                else:
                    conf = default_conf if v is not None else 0.72
            else:
                conf = max(0.0, min(1.0, float(raw_c)))
            needs_review = conf < self.review_threshold
            if needs_review:
                low_confidence_fields.append(k)
            field_results[k] = {
                "value": v,
                "value_type": _TYPE_MAP.get(k, "string"),
                "confidence": round(conf, 3),
                "needs_review": needs_review,
                "status": "pending_review" if needs_review else "auto_approved",
            }

        avg_confidence = round(
            sum(f["confidence"] for f in field_results.values()) / len(field_results),
            3,
        )
        auto_approved = len(low_confidence_fields) == 0

        if media_id:
            self._save_to_neon(media_id, field_results)

        out: Dict[str, Any] = {
            "success": True,
            "extraction_mode": "rule_parser" if fallback else "llm",
            "fields": fields_json,
            "typed_fields": typed_fields,
            "field_details": field_results,
            "average_confidence": avg_confidence,
            "review_threshold": self.review_threshold,
            "auto_approved": auto_approved,
            "low_confidence_fields": low_confidence_fields,
            "attempts": attempts,
            "validation_errors": list(validation_errors or []),
        }
        if fallback:
            out["fallback"] = True
            if fallback_note:
                out["validation_note"] = fallback_note
        return out

    def extract_from_text(
        self,
        text: str,
        media_id: Optional[str] = None,
        max_retries: int = 2,
        completion_fn: Optional[Callable[[List[Dict[str, str]], str], str]] = None,
        use_llm: bool = True,
        use_cache: bool = True,
    ) -> Dict[str, Any]:
        """
        Extracts 12 structured fields from raw document text, validates with Pydantic
        (`date`, `Decimal`, `Enum`), retries on schema validation failure, attaches
        per-field confidence scores, caches identical documents, and logs to Neon DB.
        """
        if not text or not text.strip():
            return {"success": False, "error": "Document text is empty."}

        doc_cache = None
        doc_cache_key = None
        if use_cache:
            try:
                from genai.caching.cache_manager import cache_manager as _cm

                doc_cache = _cm
                doc_hash = _cm.hash_document_content(text)
                doc_cache_key = f"doc_extract:{self.model_name}:{bool(use_llm)}:{doc_hash}"
                with trace_span("cache", "cache.document_lookup", {"doc_hash": doc_hash[:12]}) as cspan:
                    hit, cached_ext = _cm.get_document(doc_cache_key)
                    if cspan is not None:
                        cspan.set_attribute("hit", bool(hit))
                    if hit and isinstance(cached_ext, dict):
                        cached_ext["cache_hit"] = True
                        if media_id:
                            cached_ext["media_id"] = media_id
                        return cached_ext
            except Exception:
                doc_cache = None

        t0 = time.perf_counter()
        tokens_used = 0
        targets = []
        if use_llm and not completion_fn:
            from genai.llm_client import build_llm_targets

            targets = build_llm_targets(
                groq_api_key=self.api_key or "",
                groq_models=[self.model_name, "openai/gpt-oss-20b", "openai/gpt-oss-120b"],
                include_groq=bool(self.api_key),
                timeout=15.0,
            )

        if completion_fn is None and not targets:
            return self._fallback_rule_extractor(
                text,
                media_id=media_id,
                error="Offline rule extraction mode." if use_llm else None,
            )

        validation_errors: List[str] = []
        messages: List[Dict[str, str]] = [
            {"role": "system", "content": DOCUMENT_EXTRACTION_PROMPT},
            {"role": "user", "content": f"DOCUMENT CONTENT:\n{text[:4000]}"},
        ]

        for attempt in range(max_retries + 1):
            try:
                if completion_fn is not None:
                    with trace_span(
                        "model",
                        f"model.custom.{self.model_name}",
                        {"model": self.model_name, "phase": "document_extraction", "attempt": attempt + 1},
                    ):
                        raw_content = completion_fn(messages, self.model_name)
                else:
                    from genai.llm_client import call_chat_completion

                    response, _target = call_chat_completion(
                        targets,
                        messages=messages,
                        temperature=self.temperature,
                        response_format={"type": "json_object"},
                        trace_phase="document_extraction",
                        trace_attrs={"attempt": attempt + 1},
                    )
                    if hasattr(response, "usage") and response.usage:
                        tokens_used += int(getattr(response.usage, "total_tokens", 0) or 0)
                    raw_content = response.choices[0].message.content or ""

                raw_json = json.loads(raw_content)
                fields_raw = raw_json.get("fields", raw_json) if isinstance(raw_json, dict) else {}
                confidences_raw = raw_json.get("confidences", {}) if isinstance(raw_json, dict) else {}

                # Validate with Pydantic typed schema
                validated_data = DocumentExtractionSchema(**fields_raw)
                result_out = self._build_extraction_result(
                    validated_data=validated_data,
                    confidences_raw=confidences_raw,
                    attempts=attempt + 1,
                    validation_errors=validation_errors,
                    media_id=media_id,
                )
                elapsed_sec = max(0.01, time.perf_counter() - t0)
                est_tokens = tokens_used or max(250, len(text[:4000]) // 4 + 200)
                # AGENT_COST_PER_1K_TOKENS is Optional; an unset rate must not
                # discard an already-validated extraction (None * float -> TypeError).
                cost_rate = _get_settings().AGENT_COST_PER_1K_TOKENS
                est_cost = (
                    round((est_tokens / 1000.0) * float(cost_rate), 6)
                    if cost_rate is not None
                    else None
                )
                if doc_cache is not None and doc_cache_key is not None:
                    doc_cache.put_document(doc_cache_key, result_out, cost=est_cost, latency=elapsed_sec)
                return result_out

            except (ValidationError, json.JSONDecodeError, Exception) as exc:
                err_msg = str(exc)
                validation_errors.append(f"Attempt {attempt + 1}: {err_msg}")
                if attempt < max_retries:
                    messages.append(
                        {
                            "role": "user",
                            "content": (
                                f"Previous extraction attempt failed validation with error: {err_msg}. "
                                "Please correct formatting and return valid JSON matching the exact 12-field schema."
                            ),
                        }
                    )
                else:
                    return self._fallback_rule_extractor(
                        text,
                        media_id=media_id,
                        error=err_msg,
                        attempts=attempt + 1,
                        validation_errors=validation_errors,
                    )

        return {"success": False, "error": "; ".join(validation_errors)}

    def _fallback_rule_extractor(
        self,
        text: str,
        media_id: Optional[str] = None,
        error: Optional[str] = None,
        attempts: int = 1,
        validation_errors: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Deterministic rule-based parser validated strictly through DocumentExtractionSchema."""
        t_lower = text.lower()
        if "bill of lading" in t_lower or "bill_of_lading" in t_lower or re.search(r"\bBOL-\d", text, re.I):
            doc_type = DocumentType.BILL_OF_LADING
        elif "inspection checklist" in t_lower or "inspection_checklist" in t_lower or re.search(r"\bIC-\d", text, re.I):
            doc_type = DocumentType.INSPECTION_CHECKLIST
        elif "work permit" in t_lower or "work_permit" in t_lower or "permit" in t_lower:
            doc_type = DocumentType.WORK_PERMIT
        elif "invoice" in t_lower or re.search(r"\bINV-\d", text, re.I):
            doc_type = DocumentType.INVOICE
        else:
            doc_type = DocumentType.DELIVERY_NOTE

        doc_no_match = re.search(
            r"\b((?:DN|WP|INV|IC|BOL|BL|DE|WO|IN|DOC)-[A-Z0-9\-]{3,20})\b",
            text,
            re.I,
        )
        if not doc_no_match:
            doc_no_match = re.search(
                r"(?:document|permit|invoice|bol|checklist|delivery\s*note|ref(?:erence)?)[ \t]*(?:id|no|#|number|ref)?[ \t]*[:#\-][ \t]*([A-Z]{1,6}[-/][A-Z0-9\-]{2,25}|(?=[A-Z0-9\-]*\d)[A-Z0-9\-]{4,25})",
                text,
                re.I,
            )
        doc_no = doc_no_match.group(1).strip() if doc_no_match else f"DOC-{uuid.uuid4().hex[:6].upper()}"

        date_match = re.search(
            r"(?:issue\s*date|date\s*issued|date|issued\s*on|inspection\s*date)\s*[:\-]?\s*(\d{4}[-/]\d{2}[-/]\d{2}|\d{2}[/-]\d{2}[/-]\d{4}|[A-Za-z]+\s+\d{1,2},\s+\d{4})",
            text,
            re.I,
        )
        if not date_match:
            date_match = re.search(r"(\d{4}-\d{2}-\d{2}|\d{2}/\d{2}/\d{4})", text)
        date_raw = date_match.group(1).strip() if date_match else DateType.today().isoformat()

        vendor_match = re.search(
            r"(?:vendor|supplier|issuer|issued\s*by|contractor|carrier)\s*[:\-]\s*(.+)",
            text,
            re.I,
        )
        if vendor_match:
            vendor_val = vendor_match.group(1).strip()
        else:
            header_lines = [
                ln.strip()
                for ln in text.splitlines()
                if ln.strip()
                and not set(ln.strip()) <= {"=", "-", "*"}
                and not re.match(r"^(?:document|date|issue|site|facility|status|total)\b", ln.strip(), re.I)
            ]
            vendor_val = header_lines[0] if header_lines else "Unknown Issuer"
            if len(vendor_val) > 95:
                vendor_val = vendor_val[:95].strip()

        site_match = re.search(
            r"(?:destination\s*facility|facility|site\s*(?:id|name)?|location)\s*[:\-]\s*(.+)",
            text,
            re.I,
        )
        site_val = site_match.group(1).strip() if site_match else "Unspecified Site"

        amt_match = re.search(
            r"(?:total\s*(?:amount\s*(?:due)?)?|amount\s*due|total\s*billable|grand\s*total)\s*[:\-]?\s*([\$€£₹]|USD|EUR|GBP|INR)?\s*([0-9][0-9,]*\.[0-9]{1,2})\s*(USD|EUR|GBP|INR)?",
            text,
            re.I,
        )
        total_amt: Optional[Decimal] = None
        currency_val: Optional[str] = None
        if amt_match:
            prefix_cur = (amt_match.group(1) or "").strip()
            total_amt = Decimal(amt_match.group(2).replace(",", ""))
            suffix_cur = (amt_match.group(3) or "").strip()
            cur_token = suffix_cur or prefix_cur
            sym_map = {"$": "USD", "€": "EUR", "£": "GBP", "₹": "INR"}
            currency_val = sym_map.get(
                cur_token,
                cur_token.upper() if cur_token.upper() in ("USD", "EUR", "GBP", "INR") else "USD",
            )

        status_match = re.search(r"(?:status|approval\s*status)\s*[:\-]\s*(approved|pending|completed|cancelled)", text, re.I)
        status_val = status_match.group(1).lower() if status_match else "approved"

        auth_match = re.search(
            r"(?:authorizer|authorized\s*by|approved\s*by|dispatched\s*by|signed\s*by|signatory)\s*[:\-]\s*(.+)",
            text,
            re.I,
        )
        authorized_val = auth_match.group(1).strip() if auth_match else "Operations Manager"

        items_match = re.search(
            r"(?:items\s*dispatched|total\s*items|items\s*count|items|quantity)\s*[:\-]?\s*(\d+)",
            text,
            re.I,
        )
        items_count = int(items_match.group(1)) if items_match else 0

        hazard_match = re.search(
            r"(?:hazard(?:\s*material)?\s*class(?:ification)?|hazard\s*category|hazard)\s*[:\-]\s*(none|flammable|corrosive|heavy_machinery|working_at_height|heavy machinery|working at height)",
            text,
            re.I,
        )
        if hazard_match:
            hazard_val = hazard_match.group(1).strip().lower().replace(" ", "_")
        elif "flammable" in t_lower:
            hazard_val = "flammable"
        elif "corrosive" in t_lower:
            hazard_val = "corrosive"
        elif "heavy_machinery" in t_lower or "heavy machinery" in t_lower:
            hazard_val = "heavy_machinery"
        elif "working_at_height" in t_lower or "working at height" in t_lower:
            hazard_val = "working_at_height"
        else:
            hazard_val = "none"

        signoff_match = re.search(
            r"(?:ehs\s*safety\s*signoff(?:\s*completed)?|safety\s*signoff)\s*[:\-]\s*(yes|no|true|false|pass|passed|fail|failed|pending)",
            text,
            re.I,
        )
        if signoff_match:
            signoff_val = signoff_match.group(1).strip().lower() in ("yes", "true", "pass", "passed")
        else:
            signoff_val = True

        def _has_noise(s: Optional[str]) -> bool:
            if not s:
                return True
            low = str(s).lower()
            return any(tok in low for tok in ("illegible", "???", "approx", "unclear", "[missing]", "unreadable"))

        confidences: Dict[str, float] = {}
        confidences["document_type"] = (
            0.94
            if (
                "bill of lading" in t_lower
                or "inspection checklist" in t_lower
                or "permit" in t_lower
                or "invoice" in t_lower
                or "delivery note" in t_lower
                or re.search(r"\b(?:DN|WP|INV|IC|BOL)-\d", text, re.I)
            )
            else 0.72
        )
        confidences["document_number"] = 0.95 if doc_no_match and not _has_noise(doc_no) else 0.54
        confidences["date"] = 0.94 if date_match else 0.52
        confidences["vendor_or_issuer"] = (
            0.93
            if (vendor_match or vendor_val != "Unknown Issuer") and not _has_noise(vendor_val)
            else 0.56
        )
        confidences["site_id_or_name"] = (
            0.93 if (site_match and site_val != "Unspecified Site" and not _has_noise(site_val)) else 0.55
        )

        is_non_billable = (
            doc_type in (DocumentType.WORK_PERMIT, DocumentType.INSPECTION_CHECKLIST)
            or "non-billable" in t_lower
        )
        if amt_match:
            has_amt_noise = bool(re.search(r"(?:approx|est\.?|~|\?\?)", text.splitlines()[-1] if text.splitlines() else "", re.I))
            confidences["total_amount"] = 0.68 if has_amt_noise else 0.94
            confidences["currency"] = 0.94 if cur_token else 0.76
        elif is_non_billable:
            confidences["total_amount"] = 0.91
            confidences["currency"] = 0.91
        else:
            confidences["total_amount"] = 0.62
            confidences["currency"] = 0.62

        confidences["status"] = 0.93 if status_match else 0.66
        confidences["authorized_by"] = (
            0.92 if (auth_match and not _has_noise(authorized_val)) else 0.58
        )
        confidences["items_count"] = 0.93 if items_match else 0.60
        confidences["hazard_classification"] = 0.92 if hazard_match else (0.86 if hazard_val != "none" else 0.72)
        confidences["safety_signoff"] = 0.94 if signoff_match else 0.60

        validated_data = DocumentExtractionSchema(
            document_type=doc_type,
            document_number=doc_no,
            date=date_raw,
            vendor_or_issuer=vendor_val,
            site_id_or_name=site_val,
            total_amount=total_amt,
            currency=currency_val,
            status=status_val,
            authorized_by=authorized_val,
            items_count=items_count,
            hazard_classification=hazard_val,
            safety_signoff=signoff_val,
        )
        return self._build_extraction_result(
            validated_data=validated_data,
            confidences_raw=confidences,
            attempts=attempts,
            validation_errors=validation_errors,
            media_id=media_id,
            fallback=True,
            fallback_note=error,
        )

    def save_to_db(
        self,
        db: Any,
        media_id: uuid.UUID,
        extraction_result: Dict[str, Any],
    ) -> Dict[str, int]:
        """Persist extracted fields via SQLAlchemy into `extractions` with review-queue status."""
        from app.models.knowledge_compliance import Extraction

        field_details = extraction_result.get("field_details") or {}
        if not field_details:
            return {"total_saved": 0, "auto_approved_fields": 0, "queued_for_review": 0}

        db.query(Extraction).filter(Extraction.media_id == media_id).delete()
        auto_cnt = 0
        review_cnt = 0

        for field_name, item in field_details.items():
            needs_rev = bool(item.get("needs_review"))
            status_str = "pending_review" if needs_rev else "auto_approved"
            if needs_rev:
                review_cnt += 1
            else:
                auto_cnt += 1

            raw_val = item.get("value")
            ext = Extraction(
                media_id=media_id,
                field_name=field_name,
                value="null" if raw_val is None else str(raw_val),
                value_type=item.get("value_type", "string"),
                confidence=float(item.get("confidence", 0.0)),
                status=status_str,
            )
            db.add(ext)

        db.flush()
        return {
            "total_saved": auto_cnt + review_cnt,
            "auto_approved_fields": auto_cnt,
            "queued_for_review": review_cnt,
        }

    def _save_to_neon(self, media_id: str, field_results: Dict[str, Dict[str, Any]]):
        """Persists extracted fields to the 'extractions' table in Neon DB with review routing status."""
        db_url = os.getenv("DATABASE_URL")
        if not db_url:
            return
        try:
            conn = psycopg2.connect(db_url)
            cur = conn.cursor()
            for field_name, item in field_results.items():
                status_str = "pending_review" if item.get("needs_review") else "auto_approved"
                cur.execute(
                    """
                    INSERT INTO extractions (id, media_id, field_name, value, value_type, confidence, status, created_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, NOW())
                    ON CONFLICT DO NOTHING;
                    """,
                    (
                        str(uuid.uuid4()),
                        media_id,
                        field_name,
                        "null" if item.get("value") is None else str(item["value"]),
                        item.get("value_type", "string"),
                        float(item["confidence"]),
                        status_str,
                    ),
                )
            conn.commit()
            cur.close()
            conn.close()
        except Exception as e:
            print(f"Warning: Failed to save extractions to Neon DB: {e}")


extractor = DocumentExtractor()
