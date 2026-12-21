"""Feature 8.2: Personal Data (PII) Detection, Face Blurring, Text Redaction, and Retention Service."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

import cv2
import numpy as np
from sqlalchemy.orm import Session

from app.config.settings import get_settings
from app.core.logging import get_logger
from app.models.inspections_media import Media

logger = get_logger("app.services.pii")

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(
    r"(?<!\w)(?:\+?\d{1,3}[\s.-]?)?(?:\(\d{3}\)|\d{3})[\s.-]?\d{3}[\s.-]?\d{4}(?!\w)"
)
_SSN_OR_NAT_ID_RE = re.compile(r"\b(?:\d{3}-\d{2}-\d{4}|\d{4}\s\d{4}\s\d{4})\b")
_LABELED_NAME_RE = re.compile(
    r"\b(Inspector|Operator|Employee|Visitor|Worker|Driver|Contact|Authorized\s+by|Signed\s+by|Issued\s+to|Name)\s*([:=])\s*([A-Z][a-z]{1,24}(?:\s+[A-Z][a-z]{1,24}){0,2})"
)
_TITLE_NAME_RE = re.compile(
    r"\b(?:Mr|Mrs|Ms|Miss|Dr)\.\s+[A-Z][a-z]{1,24}(?:\s+[A-Z][a-z]{1,24}){0,2}\b"
)

_SENSITIVE_FIELD_KEYS = {
    "authorized_by",
    "signed_by",
    "inspector_name",
    "operator_name",
    "driver_name",
    "contact_name",
    "contact_email",
    "contact_phone",
    "email",
    "phone",
    "ssn",
    "national_id",
}


class PIIService:
    """Technical controls for face blurring, document/OCR PII redaction, and retention enforcement."""

    _face_cascade: Optional[cv2.CascadeClassifier] = None

    @classmethod
    def _get_face_cascade(cls) -> Optional[cv2.CascadeClassifier]:
        if cls._face_cascade is not None:
            return cls._face_cascade
        try:
            cascade_path = str(Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml")
            cascade = cv2.CascadeClassifier(cascade_path)
            if cascade.empty():
                return None
            cls._face_cascade = cascade
            return cascade
        except Exception as exc:
            logger.warning(f"Face cascade initialization skipped: {exc}")
            return None

    @classmethod
    def detect_face_boxes(cls, image_bgr: np.ndarray) -> List[Tuple[int, int, int, int]]:
        """Return detected face boxes as (x, y, w, h) tuples using OpenCV Haar cascade."""
        if image_bgr is None or image_bgr.size == 0:
            return []
        cascade = cls._get_face_cascade()
        if cascade is None:
            return []
        gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)
        faces = cascade.detectMultiScale(
            gray,
            scaleFactor=1.1,
            minNeighbors=4,
            minSize=(24, 24),
        )
        if faces is None or len(faces) == 0:
            return []
        return [(int(x), int(y), int(w), int(h)) for (x, y, w, h) in faces]

    @classmethod
    def blur_faces_in_image(
        cls,
        image_path: str,
        *,
        output_path: Optional[str] = None,
        extra_boxes: Optional[Sequence[Sequence[float]]] = None,
    ) -> Dict[str, Any]:
        """
        Blur any detected human faces (and optional explicit [x1, y1, x2, y2] regions)
        in `image_path` and persist to `output_path` (or overwrite in place).
        """
        img = cv2.imread(image_path)
        if img is None:
            return {"redacted": False, "faces_detected": 0, "boxes": []}

        h_img, w_img = img.shape[:2]
        boxes_xywh = list(cls.detect_face_boxes(img))

        for box in extra_boxes or []:
            if isinstance(box, (list, tuple)) and len(box) == 4:
                x1, y1, x2, y2 = [int(round(float(v))) for v in box]
                if x2 > x1 and y2 > y1:
                    boxes_xywh.append((x1, y1, x2 - x1, y2 - y1))

        applied_boxes: List[List[int]] = []
        for (x, y, w, h) in boxes_xywh:
            x1 = max(0, x)
            y1 = max(0, y)
            x2 = min(w_img, x + w)
            y2 = min(h_img, y + h)
            if x2 <= x1 or y2 <= y1:
                continue
            roi = img[y1:y2, x1:x2]
            if roi.size == 0:
                continue
            kx = max(15, ((x2 - x1) // 2) | 1)
            ky = max(15, ((y2 - y1) // 2) | 1)
            img[y1:y2, x1:x2] = cv2.GaussianBlur(roi, (kx, ky), 30)
            applied_boxes.append([x1, y1, x2, y2])

        target_path = output_path or image_path
        if applied_boxes or (output_path and output_path != image_path):
            cv2.imwrite(target_path, img)

        return {
            "redacted": bool(applied_boxes),
            "faces_detected": len(applied_boxes),
            "boxes": applied_boxes,
            "output_path": target_path,
        }

    @classmethod
    def redact_pii_text(cls, text: Optional[str]) -> Tuple[str, Dict[str, int]]:
        """Mask emails, phone numbers, national IDs, and labeled/titled personal names in text."""
        if not text:
            return text or "", {"emails": 0, "phones": 0, "ids": 0, "names": 0, "total": 0}

        counts = {"emails": 0, "phones": 0, "ids": 0, "names": 0}
        out = str(text)

        out, counts["emails"] = _EMAIL_RE.subn("[REDACTED_EMAIL]", out)
        out, counts["ids"] = _SSN_OR_NAT_ID_RE.subn("[REDACTED_ID]", out)
        out, counts["phones"] = _PHONE_RE.subn("[REDACTED_PHONE]", out)

        def _mask_labeled(match: re.Match) -> str:
            counts["names"] += 1
            return f"{match.group(1)}{match.group(2)} [REDACTED_NAME]"

        out = _LABELED_NAME_RE.sub(_mask_labeled, out)

        def _mask_titled(_match: re.Match) -> str:
            counts["names"] += 1
            return "[REDACTED_NAME]"

        out = _TITLE_NAME_RE.sub(_mask_titled, out)
        counts["total"] = sum(counts.values())
        return out, counts

    @classmethod
    def redact_document_fields(cls, fields: Dict[str, Any]) -> Tuple[Dict[str, Any], int]:
        """Redact personal data within structured extracted document fields."""
        if not isinstance(fields, dict):
            return {}, 0
        redactions = 0
        cleaned: Dict[str, Any] = {}
        for key, val in fields.items():
            key_low = str(key).strip().lower()
            if key_low in _SENSITIVE_FIELD_KEYS and isinstance(val, str) and val.strip():
                if "@" in val:
                    cleaned[key] = "[REDACTED_EMAIL]"
                elif any(ch.isdigit() for ch in val) and "phone" in key_low:
                    cleaned[key] = "[REDACTED_PHONE]"
                elif key_low in {"ssn", "national_id"}:
                    cleaned[key] = "[REDACTED_ID]"
                else:
                    cleaned[key] = "[REDACTED_NAME]"
                redactions += 1
            elif isinstance(val, str):
                masked, counts = cls.redact_pii_text(val)
                cleaned[key] = masked
                redactions += counts["total"]
            elif isinstance(val, dict):
                nested, nested_cnt = cls.redact_document_fields(val)
                cleaned[key] = nested
                redactions += nested_cnt
            else:
                cleaned[key] = val
        return cleaned, redactions

    @classmethod
    def purge_expired_records(
        cls,
        db: Session,
        *,
        pii_retention_days: Optional[int] = None,
        document_retention_days: Optional[int] = None,
    ) -> Dict[str, int]:
        """
        Enforce documented retention & deletion policy:
        - Archive/expire uploaded document chunks past `DOCUMENT_RETENTION_DAYS`.
        - Anonymize GPS/device personal metadata & deactivate expired media rows past `PII_RETENTION_DAYS`.
        """
        from app.services.document_ingestion_service import DocumentIngestionService

        settings = get_settings()
        eff_doc_days = int(document_retention_days or settings.DOCUMENT_RETENTION_DAYS)
        eff_pii_days = int(pii_retention_days or settings.PII_RETENTION_DAYS)

        doc_res = DocumentIngestionService.cleanup_expired_document_chunks(
            db, retention_days=eff_doc_days
        )

        cutoff = datetime.now(timezone.utc) - timedelta(days=eff_pii_days)
        expired_media = (
            db.query(Media)
            .filter(Media.is_active.is_(True), Media.created_at < cutoff)
            .all()
        )
        anonymized_media = 0
        for item in expired_media:
            meta = dict(item.metadata_json) if isinstance(item.metadata_json, dict) else {}
            meta.pop("gps", None)
            meta.pop("user_agent", None)
            meta.pop("annotated_preview_jpeg_b64", None)
            meta["pii_purged_at"] = datetime.now(timezone.utc).isoformat()
            item.metadata_json = meta
            item.is_active = False
            anonymized_media += 1

        if anonymized_media:
            db.commit()

        return {
            "expired_documents": int(doc_res.get("deleted_documents", 0)),
            "expired_document_chunks": int(doc_res.get("deleted_chunks", 0)),
            "deactivated_media_records": anonymized_media,
            "pii_retention_days": eff_pii_days,
            "document_retention_days": eff_doc_days,
        }
