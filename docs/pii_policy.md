# SiteSense Personal Data (PII) Handling, Redaction & Retention Policy (M8.2)

This policy defines how SiteSense identifies, restricts, redacts, retains, and deletes Personal Identifiable Information (PII) across site photographs, videos, OCR captures, documents, and audit telemetry.

---

## 1. Categories of Personal Data Processed

| Data Category | Source | Examples | Legal / Compliance Risk |
| :--- | :--- | :--- | :--- |
| **Visual Biometric / Identity Data** | Site camera images & videos | Worker/visitor faces captured during safety inspections | Privacy / GDPR / workplace consent |
| **Personal Text & Contact Data** | Uploaded delivery notes, permits, ID cards, OCR scans | Names (`Inspector`, `Authorized by`, `Mr./Ms.`), emails, phone numbers, national ID / SSN numbers | Unauthorized disclosure |
| **Location & Device Telemetry** | Upload capture metadata | Exact GPS latitude/longitude, client `User-Agent`, uploader identity | Employee tracking / metadata exposure |
| **Operational Credentials & Secrets** | Agent tool parameters, logs | Bearer tokens, DB DSNs, API keys | Credential leakage |

---

## 2. Technical Controls Implemented

### 2.1 Image Face Redaction (`PIIService.blur_faces_in_image`)
- Implemented in [`backend/app/services/pii_service.py`](../backend/app/services/pii_service.py) and invoked automatically during evidence annotation in [`backend/app/services/detection_service.py`](../backend/app/services/detection_service.py) when `PII_REDACT_FACES=True`.
- OpenCV Haar Cascade frontal-face detection (`haarcascade_frontalface_default.xml`) locates faces and applies Gaussian blurring (`sigma=30`) on persisted annotated visual evidence so PPE/zone compliance remains auditable without exposing worker identities.

### 2.2 Document & OCR Text PII Masking (`PIIService.redact_pii_text` & `redact_document_fields`)
- Implemented in [`backend/app/services/pii_service.py`](../backend/app/services/pii_service.py) and enforced in [`backend/app/services/ocr_service.py`](../backend/app/services/ocr_service.py) when `PII_REDACT_DOCUMENTS=True`.
- Masks personal data before persistence/indexing:
  - Email addresses -> `[REDACTED_EMAIL]`
  - Phone numbers -> `[REDACTED_PHONE]`
  - National IDs / SSNs -> `[REDACTED_ID]`
  - Personal names in titled (`Mr./Ms./Dr.`) or labeled (`Inspector:`, `Authorized by:`, `Name:`) fields -> `[REDACTED_NAME]`

### 2.3 Site-Scoped Access Restriction (Least Privilege)
- All media downloads (`GET /api/v1/media/{media_id}/download`, `/annotated`), OCR outputs, extractions, detections, and reports enforce `verify_site_access(...)`, company-level tenant isolation, and role checks (`admin`, `manager`, `field`, `reviewer`). Cross-site and cross-company requests are rejected with HTTP `403`.
- Agent run tool arguments/results are automatically scrubbed by `redact(...)` in [`backend/app/services/agent_run_service.py`](../backend/app/services/agent_run_service.py).

---

## 3. Data Retention & Deletion Policy

1. **Uploaded Document Chunks (`DOCUMENT_RETENTION_DAYS = 30`)**:
   - Uploaded documents ingested for search auto-expire after `DOCUMENT_RETENTION_DAYS` (default **30 days**) via `DocumentIngestionService.cleanup_expired_document_chunks(db)` and are marked inactive + purged from retrieval caches.
2. **Inspection Media & Capture Telemetry (`PII_RETENTION_DAYS = 90`)**:
   - Media records older than `PII_RETENTION_DAYS` (default **90 days**) are processed by `PIIService.purge_expired_records(db)` (and `POST /api/v1/admin/privacy/purge`), which strips `gps`, `user_agent`, and inline base64 previews, records `pii_purged_at`, and deactivates expired records.
3. **Audit & Compliance Logs (`audit_retention_days = 365`)**:
   - System audit events exclude raw biometric images and record only actor identifiers, timestamps, and non-sensitive action summaries.
4. **Right-to-Deletion & Erasure Requests**:
   - Administrators may trigger `POST /api/v1/admin/privacy/purge` (audited via `pii_retention_purge_executed`) or deactivate site/company assets via `DELETE /api/v1/sites/{id}` and `DELETE /api/v1/inspections/{id}`.

---

## 4. Configuration Reference

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `PII_REDACT_FACES` | `True` | Enable automatic Gaussian blurring of faces on annotated inspection images |
| `PII_REDACT_DOCUMENTS` | `True` | Enable regex + field redaction of personal names, emails, phones, and IDs in OCR outputs |
| `PII_RETENTION_DAYS` | `90` | Days before personal metadata (`gps`, `user_agent`, previews) on inspection media is anonymized |
| `DOCUMENT_RETENTION_DAYS` | `30` | Days before uploaded non-policy document chunks expire from vector/keyword indexes |
