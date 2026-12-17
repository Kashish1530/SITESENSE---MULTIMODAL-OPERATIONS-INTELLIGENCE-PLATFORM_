"""
SITESENSE - Document Extraction & Confidence Benchmark (Features 3.4 & 3.5)
Evaluates structured extraction against 32 hand-keyed ground-truth documents
(`genai/evaluation/extraction_ground_truth.json`) and performs ground-truth
threshold tuning across 38 total calibration documents (32 clean + 6 ambiguous/noisy)
to balance Auto-Approval Rate against Auto-Approved Error Rate.
"""

import argparse
import json
from pathlib import Path
import sys
import time
from typing import Any, Dict, List

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from genai.extraction.document_extractor import DocumentExtractor


GROUND_TRUTH_PATH = PROJECT_ROOT / "genai" / "evaluation" / "extraction_ground_truth.json"
BENCHMARK_OUTPUT_PATH = PROJECT_ROOT / "genai" / "evaluation" / "extraction_benchmark_results.json"
TUNING_OUTPUT_PATH = PROJECT_ROOT / "genai" / "evaluation" / "extraction_threshold_tuning.json"


# 6 degraded / noisy / incomplete scans paired with clean hand-keyed ground truth
# (~15.8% of the 38-document calibration corpus) to measure real confidence-threshold trade-offs.
NOISY_CALIBRATION_DOCUMENTS: List[Dict[str, Any]] = [
    {
        "id": "CAL_NOISY_01",
        "raw_text": (
            "APEX LOGISTICS SUPPLY CO.\n"
            "DOCUMENT: DELIVERY NOTE\n"
            "Document ID: DN-2026-9001\n"
            "Date: 2026-11-21\n"
            "Items Dispatched: 10 pallets\n"
            "Status: approved\n"
            "Safety Signoff: YES\n"
            "Total Amount Due: $1,250.00 USD"
        ),
        "ground_truth": {
            "document_type": "delivery_note",
            "document_number": "DN-2026-9001",
            "date": "2026-11-21",
            "vendor_or_issuer": "APEX LOGISTICS SUPPLY CO.",
            "site_id_or_name": "Site 12 - Retail Superstore",
            "total_amount": 1250.0,
            "currency": "USD",
            "status": "approved",
            "authorized_by": "Priya Patel",
            "items_count": 10,
            "hazard_classification": "none",
            "safety_signoff": True,
        },
    },
    {
        "id": "CAL_NOISY_02",
        "raw_text": (
            "SafeWork Compliance Ltd\n"
            "DOCUMENT: WORK PERMIT\n"
            "Permit ID: WP-2026-9002\n"
            "Site: Site 7 - Construction Facility\n"
            "Authorized By: Chief Safety Officer\n"
            "Status: approved\n"
            "Hazard Classification: working_at_height\n"
            "Non-billable operational permit"
        ),
        "ground_truth": {
            "document_type": "work_permit",
            "document_number": "WP-2026-9002",
            "date": "2026-11-18",
            "vendor_or_issuer": "SafeWork Compliance Ltd",
            "site_id_or_name": "Site 7 - Construction Facility",
            "total_amount": None,
            "currency": None,
            "status": "approved",
            "authorized_by": "Chief Safety Officer",
            "items_count": 5,
            "hazard_classification": "working_at_height",
            "safety_signoff": False,
        },
    },
    {
        "id": "CAL_NOISY_03",
        "raw_text": (
            "EuroLift Material Handling\n"
            "INVOICE #INV-2026-9003\n"
            "Issue Date: 2026-11-19\n"
            "Facility: Regional Distribution Center\n"
            "Approved By: Elena Rostova\n"
            "Status: pending\n"
            "Quantity: 3 forklifts\n"
            "Hazard Category: heavy_machinery\n"
            "Safety Signoff: YES"
        ),
        "ground_truth": {
            "document_type": "invoice",
            "document_number": "INV-2026-9003",
            "date": "2026-11-19",
            "vendor_or_issuer": "EuroLift Material Handling",
            "site_id_or_name": "Regional Distribution Center",
            "total_amount": 18500.0,
            "currency": "EUR",
            "status": "pending",
            "authorized_by": "Elena Rostova",
            "items_count": 3,
            "hazard_classification": "heavy_machinery",
            "safety_signoff": True,
        },
    },
    {
        "id": "CAL_NOISY_04",
        "raw_text": (
            "Vendor: Approx ??? Carriers\n"
            "DOCUMENT: DELIVERY NOTE\n"
            "Document ID: DN-2026-9004\n"
            "Date: 2026-11-22\n"
            "Site: Harbor Freight Depot\n"
            "Authorized By: Sarah Jenkins\n"
            "Status: approved\n"
            "Items: 7 crates\n"
            "Hazard Classification: none\n"
            "Safety Signoff: YES\n"
            "Total Amount: approx $980.00"
        ),
        "ground_truth": {
            "document_type": "delivery_note",
            "document_number": "DN-2026-9004",
            "date": "2026-11-22",
            "vendor_or_issuer": "Metro Cold-Chain Carriers",
            "site_id_or_name": "Harbor Freight Depot",
            "total_amount": 1980.0,
            "currency": "USD",
            "status": "approved",
            "authorized_by": "Sarah Jenkins",
            "items_count": 7,
            "hazard_classification": "none",
            "safety_signoff": True,
        },
    },
    {
        "id": "CAL_NOISY_05",
        "raw_text": (
            "FireGuard Audit Team\n"
            "INSPECTION CHECKLIST\n"
            "Date: 2026-11-20\n"
            "Facility: Eastside Terminal 4\n"
            "Approved By: David Morales\n"
            "Items Count: 16 hydrants\n"
            "Hazard Category: flammable\n"
            "Safety Signoff: FAIL"
        ),
        "ground_truth": {
            "document_type": "inspection_checklist",
            "document_number": "IC-2026-9005",
            "date": "2026-11-20",
            "vendor_or_issuer": "FireGuard Audit Team",
            "site_id_or_name": "Eastside Terminal 4",
            "total_amount": None,
            "currency": None,
            "status": "pending",
            "authorized_by": "David Morales",
            "items_count": 16,
            "hazard_classification": "flammable",
            "safety_signoff": False,
        },
    },
    {
        "id": "CAL_NOISY_06",
        "raw_text": (
            "Atlantic Freight Lines\n"
            "DOCUMENT: BILL OF LADING\n"
            "BOL ID: BOL-2026-9006\n"
            "Date: 2026-11-23\n"
            "Destination Facility: North Quay Cold Store\n"
            "Status: completed\n"
            "Items Dispatched: 14 containers\n"
            "Hazard Classification: corrosive\n"
            "Safety Signoff: YES\n"
            "Total Amount Due: £3,400.00 GBP"
        ),
        "ground_truth": {
            "document_type": "bill_of_lading",
            "document_number": "BOL-2026-9006",
            "date": "2026-11-23",
            "vendor_or_issuer": "Atlantic Freight Lines",
            "site_id_or_name": "North Quay Cold Store",
            "total_amount": 3400.0,
            "currency": "GBP",
            "status": "completed",
            "authorized_by": "Marcus Vance",
            "items_count": 14,
            "hazard_classification": "corrosive",
            "safety_signoff": True,
        },
    },
]


def load_ground_truth_documents(path: Path = GROUND_TRUTH_PATH) -> List[Dict[str, Any]]:
    """Load the fixed hand-keyed ground-truth documents (>= 30 docs)."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    docs = payload.get("documents", [])
    if len(docs) < 30:
        raise ValueError(f"Expected >= 30 ground truth documents, got {len(docs)}")
    return docs


def _values_match(gt_val: Any, pred_val: Any) -> bool:
    if hasattr(pred_val, "value"):
        pred_val = pred_val.value
    if hasattr(gt_val, "value"):
        gt_val = gt_val.value

    if (gt_val is None or str(gt_val).lower() == "none") and (
        pred_val is None or str(pred_val).lower() in ("none", "null")
    ):
        return True
    if gt_val is None or pred_val is None:
        return False
    if isinstance(gt_val, bool):
        return bool(pred_val) is gt_val
    if isinstance(gt_val, (int, float)) and not isinstance(gt_val, bool):
        try:
            return abs(float(gt_val) - float(pred_val)) < 0.01
        except (ValueError, TypeError):
            return False
    return str(gt_val).strip().lower() == str(pred_val).strip().lower()


def tune_confidence_threshold(
    thresholds: List[float] | None = None,
    use_llm: bool = False,
    save_report: bool = True,
) -> Dict[str, Any]:
    """Sweep candidate confidence thresholds on clean + degraded ground truth (38 docs)."""
    if thresholds is None:
        thresholds = [0.50, 0.65, 0.75, 0.85, 0.90, 0.95]

    corpus = load_ground_truth_documents() + NOISY_CALIBRATION_DOCUMENTS
    total_docs = len(corpus)
    sweep_results: List[Dict[str, Any]] = []

    print("\n" + "=" * 80)
    print(f"   THRESHOLD TUNING SWEEP ACROSS {total_docs} GROUND-TRUTH DOCUMENTS (FEATURE 3.5)")
    print("=" * 80)
    print(f"{'Threshold':<12} | {'Auto-Approved':<16} | {'Review Queue':<15} | {'Auto-Approved Err':<18}")
    print("-" * 80)

    for thresh in thresholds:
        extractor = DocumentExtractor(review_threshold=thresh)
        auto_cnt = 0
        review_cnt = 0
        auto_err_cnt = 0

        for doc in corpus:
            res = extractor.extract_from_text(doc["raw_text"], max_retries=1, use_llm=use_llm)
            gt = doc["ground_truth"]
            extracted = res.get("fields", {})
            has_error = any(not _values_match(gt_v, extracted.get(k)) for k, gt_v in gt.items())

            if res.get("auto_approved"):
                auto_cnt += 1
                if has_error:
                    auto_err_cnt += 1
            else:
                review_cnt += 1

        auto_rate = round(auto_cnt / total_docs * 100.0, 2)
        review_rate = round(review_cnt / total_docs * 100.0, 2)
        auto_err_rate = round((auto_err_cnt / auto_cnt * 100.0) if auto_cnt > 0 else 0.0, 2)

        row = {
            "threshold": thresh,
            "total_documents": total_docs,
            "auto_approved_count": auto_cnt,
            "review_queue_count": review_cnt,
            "auto_approval_rate_pct": auto_rate,
            "review_queue_rate_pct": review_rate,
            "auto_approved_errors": auto_err_cnt,
            "error_in_auto_approved_pct": auto_err_rate,
        }
        sweep_results.append(row)
        print(
            f"{thresh:<12.2f} | {auto_cnt:2d} ({auto_rate:5.1f}%)    | "
            f"{review_cnt:2d} ({review_rate:5.1f}%)   | {auto_err_cnt:2d} ({auto_err_rate:5.2f}%)"
        )

    # Optimal threshold: zero errors inside auto-approved items with maximum auto-approval rate,
    # preferring the highest safety margin up to 0.85 among tied zero-error candidates.
    zero_err_candidates = [r for r in sweep_results if r["auto_approved_errors"] == 0 and r["auto_approved_count"] > 0]
    best = (
        max(
            zero_err_candidates,
            key=lambda r: (r["auto_approval_rate_pct"], r["threshold"] <= 0.85, r["threshold"]),
        )
        if zero_err_candidates
        else min(sweep_results, key=lambda r: (r["error_in_auto_approved_pct"], -r["auto_approval_rate_pct"]))
    )

    print("-" * 80)
    print(
        f"TUNED OPTIMAL THRESHOLD: {best['threshold']:.2f} "
        f"(Auto-approval: {best['auto_approval_rate_pct']:.1f}%, "
        f"Review Queue: {best['review_queue_rate_pct']:.1f}%, "
        f"Error Rate in Auto-Approved: {best['error_in_auto_approved_pct']:.2f}%)"
    )

    summary = {
        "total_calibration_documents": total_docs,
        "clean_documents": total_docs - len(NOISY_CALIBRATION_DOCUMENTS),
        "noisy_ambiguous_documents": len(NOISY_CALIBRATION_DOCUMENTS),
        "selected_threshold": best["threshold"],
        "selected_metrics": best,
        "sweep": sweep_results,
    }
    if save_report:
        TUNING_OUTPUT_PATH.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def run_extraction_benchmark(
    use_llm: bool = False,
    save_report: bool = True,
) -> Dict[str, Any]:
    print("=" * 80)
    print("   SITESENSE - STRUCTURED DOCUMENT EXTRACTION BENCHMARK (FEATURES 3.4 & 3.5)")
    print("=" * 80)

    extractor = DocumentExtractor()
    test_docs = load_ground_truth_documents()
    print(f"Total hand-keyed benchmark documents: {len(test_docs)} (use_llm={use_llm})")

    fields_list = list(test_docs[0]["ground_truth"].keys())
    field_correct_counts = {field: 0 for field in fields_list}
    total_fields_tested = {field: 0 for field in fields_list}

    total_docs = len(test_docs)
    auto_approved_count = 0
    auto_approved_errors = 0
    review_queue_count = 0
    per_doc_mismatches: List[Dict[str, Any]] = []
    observed_modes = set()

    print("\nExtracting and scoring documents...")
    start_time = time.time()

    for idx, doc in enumerate(test_docs, 1):
        res = extractor.extract_from_text(
            doc["raw_text"],
            max_retries=1,
            use_llm=use_llm,
        )
        observed_modes.add(res.get("extraction_mode", "unknown"))
        gt = doc["ground_truth"]
        extracted_fields = res.get("fields", {})
        doc_has_error = False
        mismatches = {}

        for field, gt_val in gt.items():
            total_fields_tested[field] += 1
            pred_val = extracted_fields.get(field)
            if _values_match(gt_val, pred_val):
                field_correct_counts[field] += 1
            else:
                doc_has_error = True
                mismatches[field] = {"expected": gt_val, "predicted": pred_val}

        if mismatches:
            per_doc_mismatches.append({"id": doc["id"], "mismatches": mismatches})

        is_auto_approved = res.get("auto_approved", True)
        if is_auto_approved:
            auto_approved_count += 1
            if doc_has_error:
                auto_approved_errors += 1
        else:
            review_queue_count += 1

        if idx % 8 == 0 or idx == total_docs:
            print(
                f"  Processed {idx:2d}/{total_docs} docs... "
                f"(Auto-approved: {auto_approved_count}, Review queue: {review_queue_count})"
            )

    elapsed = time.time() - start_time

    print("\n" + "-" * 80)
    print("PER-FIELD EXTRACTION ACCURACY (FEATURE 3.4):")
    print("-" * 80)
    print(f"{'Field Name':<28} | {'Tested':<8} | {'Correct':<8} | {'Accuracy':<10}")
    print("-" * 80)

    total_correct_all = 0
    total_tested_all = 0
    per_field_accuracy: Dict[str, Dict[str, Any]] = {}

    for field, correct in field_correct_counts.items():
        tested = total_fields_tested[field]
        acc = round((correct / tested * 100) if tested > 0 else 0.0, 2)
        total_correct_all += correct
        total_tested_all += tested
        per_field_accuracy[field] = {
            "tested": tested,
            "correct": correct,
            "accuracy_pct": acc,
        }
        print(f"{field:<28} | {tested:<8} | {correct:<8} | {acc:.1f}%")

    overall_field_acc = round(
        (total_correct_all / total_tested_all * 100) if total_tested_all > 0 else 0.0,
        2,
    )
    print("-" * 80)
    print(
        f"OVERALL FIELD ACCURACY : {overall_field_acc:.2f}% "
        f"({total_correct_all}/{total_tested_all} fields correct)"
    )

    auto_approval_rate = round((auto_approved_count / total_docs * 100), 2)
    review_rate = round((review_queue_count / total_docs * 100), 2)
    error_in_auto_approved = round(
        (auto_approved_errors / auto_approved_count * 100) if auto_approved_count > 0 else 0.0,
        2,
    )

    print("\n" + "-" * 80)
    print("EXTRACTION CONFIDENCE & REVIEW QUEUE METRICS (FEATURE 3.5):")
    print("-" * 80)
    print(f"  Confidence Review Threshold       : {extractor.review_threshold}")
    print(f"  Total Documents Evaluated         : {total_docs}")
    print(f"  Auto-Approved Documents           : {auto_approved_count} ({auto_approval_rate:.1f}%)")
    print(f"  Routed to Human Review Queue      : {review_queue_count} ({review_rate:.1f}%)")
    print(f"  Error Rate in Auto-Approved Items : {error_in_auto_approved:.2f}%")
    print(f"  Benchmark Execution Latency       : {elapsed:.3f}s ({elapsed/total_docs:.4f}s per doc)")
    print("-" * 80)

    tuning_summary = tune_confidence_threshold(use_llm=use_llm, save_report=save_report)

    report = {
        "total_documents": total_docs,
        "fields_per_document": len(fields_list),
        "mode": (
            next(iter(observed_modes))
            if len(observed_modes) == 1
            else "mixed" if observed_modes else "unknown"
        ),
        "requested_mode": "llm" if use_llm else "validated_rule_parser",
        "overall_field_accuracy_pct": overall_field_acc,
        "total_fields_correct": total_correct_all,
        "total_fields_tested": total_tested_all,
        "per_field_accuracy": per_field_accuracy,
        "auto_approved_count": auto_approved_count,
        "auto_approval_rate_pct": auto_approval_rate,
        "review_queue_count": review_queue_count,
        "review_queue_rate_pct": review_rate,
        "error_in_auto_approved_pct": error_in_auto_approved,
        "threshold_tuning": tuning_summary,
        "mismatches": per_doc_mismatches,
        "elapsed_seconds": round(elapsed, 3),
    }

    if save_report:
        BENCHMARK_OUTPUT_PATH.write_text(json.dumps(report, indent=2), encoding="utf-8")

    assert total_docs >= 30, f"Must evaluate at least 30 documents, evaluated {total_docs}"
    assert overall_field_acc >= 85.0, f"Field accuracy must be >= 85.0%, got {overall_field_acc:.2f}%"
    print("\n-> ALL ACCEPTANCE CRITERIA FOR FEATURES 3.4 & 3.5 PASSED SUCCESSFULLY!\n")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Evaluate structured document extraction & confidence threshold tuning.")
    parser.add_argument("--llm", action="store_true", help="Run benchmark using configured Groq LLM instead of offline validated parser.")
    args = parser.parse_args()
    run_extraction_benchmark(use_llm=args.llm)
