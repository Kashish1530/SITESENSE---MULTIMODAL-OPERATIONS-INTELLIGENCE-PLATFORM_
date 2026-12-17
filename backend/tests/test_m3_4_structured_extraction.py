"""M3.4 Structured document extraction verification tests."""

from datetime import date as DateType
from decimal import Decimal
import json
from pathlib import Path
import sys

import pytest
from pydantic import ValidationError

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from genai.evaluation.evaluate_extractions import (
    load_ground_truth_documents,
    run_extraction_benchmark,
)
from genai.extraction.document_extractor import (
    CurrencyEnum,
    DocumentExtractionSchema,
    DocumentExtractor,
    DocumentStatus,
    DocumentType,
    HazardClass,
)


def test_typed_schema_enforces_dates_decimals_and_enums():
    """Validate 12 defined fields use real date, Decimal, and Enum types."""
    schema = DocumentExtractionSchema(
        document_type="INVOICE",
        document_number="INV-2026-3099",
        date="15/11/2026",
        vendor_or_issuer="Apex Logistics Supply Co.",
        site_id_or_name="Site 12 - Retail Superstore",
        total_amount="$1,450.5",
        currency="usd",
        status="Approved",
        authorized_by="Priya Patel",
        items_count=12,
        hazard_classification="Heavy Machinery",
        safety_signoff="YES",
    )

    assert len(DocumentExtractionSchema.model_fields) == 12
    assert isinstance(schema.date, DateType)
    assert schema.date == DateType(2026, 11, 15)
    assert isinstance(schema.total_amount, Decimal)
    assert schema.total_amount == Decimal("1450.50")
    assert schema.document_type is DocumentType.INVOICE
    assert schema.currency is CurrencyEnum.USD
    assert schema.status is DocumentStatus.APPROVED
    assert schema.hazard_classification is HazardClass.HEAVY_MACHINERY
    assert schema.safety_signoff is True

    with pytest.raises(ValidationError):
        DocumentExtractionSchema(
            document_type="invalid_type",
            document_number="INV-2026-3099",
            date="2026-11-15",
            vendor_or_issuer="Apex",
            site_id_or_name="Site 12",
            total_amount=100,
            currency="USD",
            status="approved",
            authorized_by="Admin",
            items_count=1,
            hazard_classification="none",
            safety_signoff=True,
        )

    with pytest.raises(ValidationError):
        DocumentExtractionSchema(
            document_type="invoice",
            document_number="INV-2026-3099",
            date="not-a-date",
            vendor_or_issuer="Apex",
            site_id_or_name="Site 12",
            total_amount=-50,
            currency="USD",
            status="approved",
            authorized_by="Admin",
            items_count=1,
            hazard_classification="none",
            safety_signoff=True,
        )


def test_retry_on_validation_failure_recovers_and_records_attempts():
    """Ensure schema ValidationError triggers retry with corrective prompt feedback."""
    calls = []

    def flaky_llm(messages, _model):
        calls.append([m["content"] for m in messages])
        if len(calls) == 1:
            return "{malformed json"
        if len(calls) == 2:
            return json.dumps(
                {
                    "fields": {
                        "document_type": "work_permit",
                        "document_number": "WP-2026-881",
                        "date": "99-99-9999",
                        "vendor_or_issuer": "SafeWork Compliance Ltd",
                        "site_id_or_name": "Site 7",
                        "total_amount": -10,
                        "currency": None,
                        "status": "unknown_status",
                        "authorized_by": "Chief Safety Officer",
                        "items_count": 4,
                        "hazard_classification": "working_at_height",
                        "safety_signoff": True,
                    }
                }
            )
        return json.dumps(
            {
                "fields": {
                    "document_type": "work_permit",
                    "document_number": "WP-2026-881",
                    "date": "2026-11-18",
                    "vendor_or_issuer": "SafeWork Compliance Ltd",
                    "site_id_or_name": "Site 7 - Construction Facility",
                    "total_amount": None,
                    "currency": None,
                    "status": "approved",
                    "authorized_by": "Chief Safety Officer",
                    "items_count": 4,
                    "hazard_classification": "working_at_height",
                    "safety_signoff": True,
                },
                "confidences": {"document_type": 0.96, "safety_signoff": 0.94},
            }
        )

    extractor = DocumentExtractor(review_threshold=0.85)
    result = extractor.extract_from_text(
        "SafeWork Compliance Ltd WORK PERMIT WP-2026-881",
        max_retries=2,
        completion_fn=flaky_llm,
    )

    assert result["success"] is True
    assert result["extraction_mode"] == "llm"
    assert result["attempts"] == 3
    assert len(result["validation_errors"]) == 2
    assert "failed validation" in calls[-1][-1].lower()
    assert isinstance(result["typed_fields"]["date"], DateType)
    assert result["typed_fields"]["document_type"] is DocumentType.WORK_PERMIT
    assert result["fields"]["document_number"] == "WP-2026-881"


def test_offline_benchmark_labels_rule_parser_as_fallback():
    extractor = DocumentExtractor()
    result = extractor.extract_from_text(
        "DELIVERY NOTE DN-2026-1\nDate: 2026-11-18\nVendor: Apex\n"
        "Site: Site 7\nItems: 1\nSafety Signoff: YES",
        use_llm=False,
        use_cache=False,
    )
    assert result["success"] is True
    assert result["extraction_mode"] == "rule_parser"
    assert result["fallback"] is True


def test_per_field_accuracy_across_at_least_30_hand_keyed_documents():
    """Verify per-field accuracy benchmark against 32 hand-keyed ground-truth documents."""
    docs = load_ground_truth_documents()
    assert len(docs) >= 30

    report = run_extraction_benchmark(use_llm=False, save_report=True)
    assert report["total_documents"] >= 30
    assert report["fields_per_document"] == 12
    assert report["overall_field_accuracy_pct"] >= 95.0
    for field_name, stats in report["per_field_accuracy"].items():
        assert stats["tested"] >= 30, f"{field_name} tested < 30"
        assert stats["accuracy_pct"] >= 90.0, f"{field_name} accuracy too low: {stats}"
