"""
Feature 8.4: One-Command Demo Seed Script for SiteSense.

Idempotently populates a fresh install with:
  - Organizations / Companies and multiple physical Sites (with spatial ZoneConfigs)
  - Demo RBAC Users (admin, manager, field, reviewer)
  - Company Safety Policies + PolicyChunks + Compliance Rules
  - Trained CV Model weights verification (`best_3.pt` / `best_2.pt`)
  - Multiple completed Inspections across sites with sample image media,
    Detections (real `[x1, y1, x2, y2]` coordinates), Findings, Extractions,
    Tickets, Reviews, and generated Reports.

Usage from repo root:
    python backend/scripts/seed_demo.py
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional
import uuid

from PIL import Image, ImageDraw
from sqlalchemy.orm import Session

SCRIPT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = SCRIPT_DIR.parent
REPO_ROOT = BACKEND_DIR.parent
for p in (str(REPO_ROOT), str(BACKEND_DIR), str(REPO_ROOT / "src")):
    if p not in sys.path:
        sys.path.insert(0, p)

from app.config.settings import get_settings  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.db.session import SessionLocal, engine  # noqa: E402
from app.models.agent_review import Review, Ticket  # noqa: E402
from app.models.computer_vision import Detection, ZoneConfig  # noqa: E402
from app.models.inspections_media import Inspection, Media  # noqa: E402
from app.models.knowledge_compliance import (  # noqa: E402
    Extraction,
    Finding,
    Policy,
    PolicyChunk,
    Rule,
)
from app.models.system import Report  # noqa: E402
from app.models.users_sites import Company, Site, User  # noqa: E402
from app.services.storage_service import storage_service  # noqa: E402


DEMO_USERS = [
    ("admin@sitesense.io", "SiteSense Admin", "admin"),
    ("manager@sitesense.io", "Operations Manager", "manager"),
    ("field1@sitesense.io", "Field Supervisor", "field"),
    ("reviewer1@sitesense.io", "Compliance Reviewer", "reviewer"),
]

DEMO_SITES = [
    {
        "name": "North Fulfillment Warehouse",
        "type": "warehouse",
        "city": "Chicago",
        "state": "Illinois",
        "country": "United States",
        "zone_name": "Loading Bay A - Walkway",
    },
    {
        "name": "South Cold-Chain Hub",
        "type": "warehouse",
        "city": "Dallas",
        "state": "Texas",
        "country": "United States",
        "zone_name": "Forklift Transit Lane",
    },
    {
        "name": "West Structural Construction Yard",
        "type": "construction",
        "city": "Phoenix",
        "state": "Arizona",
        "country": "United States",
        "zone_name": "Crane Rigging Perimeter",
    },
]

DEMO_POLICIES = [
    {
        "title": "PPE-001 Mandatory Personal Protective Equipment Policy",
        "version": "v2026.1",
        "source_file": "Warehouse_Safety_Handbook.pdf",
        "description": "Governs head protection, high-visibility vests, and protective footwear in active zones.",
        "chunks": [
            (
                1,
                "PPE-001 · Head Protection",
                "All personnel entering active loading bays, crane yards, or forklift aisles must wear ANSI-certified safety helmets (hardhats) secured with chin straps.",
            ),
            (
                2,
                "PPE-002 · High-Visibility Vests",
                "High-visibility Class 2 safety vests must be worn over outer clothing whenever workers share floor space with powered industrial trucks.",
            ),
        ],
    },
    {
        "title": "WHP-004 Emergency Walkway & Fire Exit Clearance",
        "version": "v2026.1",
        "source_file": "Warehouse_Traffic_Management_and_Pedestrian_Segregation_Policy.pdf",
        "description": "Requires 1.2m unobstructed pedestrian egress routes and accessible fire extinguishers.",
        "chunks": [
            (
                3,
                "WHP-004 · Walkway Clearance",
                "Pallets, shrink-wrap cages, and loose cartons must never obstruct marked pedestrian walkways or emergency exit doors.",
            ),
            (
                5,
                "FSR-002 · Fire Safety Equipment Access",
                "Fire extinguishers and fire hose cabinets must remain clearly signed and unobstructed within a 1.0 meter radius.",
            ),
        ],
    },
]

DEMO_RULES = [
    {
        "name": "Demo Mandatory Safety Helmet",
        "description": "Workers inside operational bays must wear safety helmets.",
        "rule_type": "required_object",
        "parameters": {
            "required_class": "safety_helmet",
            "recommendation": "Issue certified hardhat immediately and brief shift supervisor.",
        },
        "policy_ref": "PPE-001 · Head Protection",
        "severity": "critical",
    },
    {
        "name": "Demo Emergency Walkway Clearance",
        "description": "Prevent pallets or obstacles from blocking emergency pedestrian lanes.",
        "rule_type": "prohibited_zone",
        "parameters": {
            "prohibited_class": "pallet",
            "recommendation": "Relocate obstructing pallets to designated racking within 15 minutes.",
        },
        "policy_ref": "WHP-004 · Walkway Clearance",
        "severity": "high",
    },
]


def verify_trained_models() -> Dict[str, Any]:
    """Check presence and size of trained CV weights referenced by Settings."""
    settings = get_settings()
    candidates = [
        Path(settings.YOLO_MODEL_PATH),
        Path(settings.YOLO_SECONDARY_MODEL_PATH),
        BACKEND_DIR / "app" / "weights" / "best_3.pt",
        BACKEND_DIR / "app" / "weights" / "best_2.pt",
    ]
    resolved: Dict[str, Dict[str, Any]] = {}
    for candidate in candidates:
        full = (BACKEND_DIR / candidate).resolve() if not candidate.is_absolute() else candidate
        if full.is_file():
            resolved[full.name] = {
                "path": str(full),
                "size_mb": round(full.stat().st_size / (1024 * 1024), 2),
                "ready": True,
            }
    return {
        "models_found": len(resolved),
        "primary_ready": any(info["ready"] for info in resolved.values()),
        "weights": resolved,
    }


def _ensure_sample_image(dest_path: Path, title: str, *, violation: bool) -> None:
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    if dest_path.is_file():
        return
    img = Image.new("RGB", (640, 480), color=(234, 240, 246))
    draw = ImageDraw.Draw(img)
    draw.rectangle([40, 60, 280, 420], outline=(37, 99, 235), width=4)
    color = (220, 38, 38) if violation else (22, 163, 74)
    draw.rectangle([340, 140, 560, 400], outline=color, width=4)
    draw.text((24, 18), f"SiteSense Demo Evidence: {title}", fill=(15, 23, 42))
    img.save(dest_path, format="JPEG", quality=88)


def run_demo_seed(
    db: Session,
    *,
    storage_dir: Optional[Path] = None,
    reports_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Idempotently seed demo company, sites, users, policies, rules, model verification, and completed inspections."""
    settings = get_settings()
    eff_storage = (storage_dir or Path(storage_service.base_dir)).resolve()
    eff_reports = (reports_dir or (REPO_ROOT / "reports" / "demo")).resolve()
    eff_storage.mkdir(parents=True, exist_ok=True)
    eff_reports.mkdir(parents=True, exist_ok=True)

    # 1. Company
    company = db.query(Company).filter(Company.code == "SITESENSE").first()
    if not company:
        company = Company(
            name="SiteSense Demo Logistics & Construction",
            code="SITESENSE",
            industry="logistics_construction",
            is_active=True,
        )
        db.add(company)
        db.flush()

    # 2. Sites + Spatial Zones
    sites_by_name: Dict[str, Site] = {}
    for spec in DEMO_SITES:
        site = db.query(Site).filter(Site.name == spec["name"]).first()
        if not site:
            site = Site(
                name=spec["name"],
                type=spec["type"],
                city=spec["city"],
                state=spec["state"],
                country=spec["country"],
                company_id=company.id,
                supervisor_name="Field Supervisor",
                active=True,
            )
            db.add(site)
            db.flush()
        elif site.company_id is None:
            site.company_id = company.id
        sites_by_name[spec["name"]] = site

        zone = (
            db.query(ZoneConfig)
            .filter(ZoneConfig.site_id == site.id, ZoneConfig.name == spec["zone_name"])
            .first()
        )
        if not zone:
            db.add(
                ZoneConfig(
                    site_id=site.id,
                    camera_id="CAM_01",
                    name=spec["zone_name"],
                    zone_type="polygon",
                    coordinates=[[0.1, 0.2], [0.85, 0.2], [0.85, 0.9], [0.1, 0.9]],
                    applicable_classes=["person", "safety_helmet", "pallet", "forklift"],
                    rules_config={"max_dwell_seconds": 15, "severity": "high"},
                    is_active=True,
                )
            )
            db.flush()

    primary_site = sites_by_name[DEMO_SITES[0]["name"]]

    # 3. Demo RBAC Users
    demo_password = settings.DEFAULT_DEMO_PASSWORD or "SiteSense@2026"
    pw_hash = hash_password(demo_password)
    users_by_email: Dict[str, User] = {}
    for email, full_name, role in DEMO_USERS:
        usr = db.query(User).filter(User.email == email).first()
        if not usr:
            usr = User(
                email=email,
                full_name=full_name,
                role=role,
                password_hash=pw_hash,
                company_id=company.id,
                company_name=company.name,
                site_id=primary_site.id if role in ("field", "reviewer") else None,
                is_active=True,
            )
            db.add(usr)
            db.flush()
        users_by_email[email] = usr

    admin_user = users_by_email["admin@sitesense.io"]
    field_user = users_by_email["field1@sitesense.io"]
    reviewer_user = users_by_email["reviewer1@sitesense.io"]

    # 4. Policies + Chunks + Rules
    policies_by_ref: Dict[str, Policy] = {}
    for pol_spec in DEMO_POLICIES:
        pol = db.query(Policy).filter(Policy.title == pol_spec["title"]).first()
        if not pol:
            pol = Policy(
                title=pol_spec["title"],
                version=pol_spec["version"],
                source_file=pol_spec["source_file"],
                description=pol_spec["description"],
                status="active",
                is_active=True,
                admin_name=admin_user.full_name,
                company_id=company.id,
            )
            db.add(pol)
            db.flush()
            for idx, (page_no, heading, text_body) in enumerate(pol_spec["chunks"]):
                db.add(
                    PolicyChunk(
                        policy_id=pol.id,
                        chunk_index=idx,
                        page_number=page_no,
                        section_heading=heading,
                        content=text_body,
                        retrieval_score=0.95,
                    )
                )
            db.flush()
        policies_by_ref[pol_spec["chunks"][0][1]] = pol

    rules_by_name: Dict[str, Rule] = {}
    for rule_spec in DEMO_RULES:
        rule = db.query(Rule).filter(Rule.name == rule_spec["name"]).first()
        if not rule:
            linked_pol = policies_by_ref.get(rule_spec["policy_ref"])
            rule = Rule(
                name=rule_spec["name"],
                description=rule_spec["description"],
                rule_type=rule_spec["rule_type"],
                parameters=rule_spec["parameters"],
                policy_ref=rule_spec["policy_ref"],
                severity=rule_spec["severity"],
                is_active=True,
                policy_id=linked_pol.id if linked_pol else None,
            )
            db.add(rule)
            db.flush()
        rules_by_name[rule_spec["name"]] = rule

    # 5. Completed Inspections across all 3 sites (4 total completed inspections)
    inspection_plans = [
        (DEMO_SITES[0]["name"], "Demo Shift Inspection #1 — North Bay PPE Check", 0, 100.0, "pass", 0.94),
        (DEMO_SITES[0]["name"], "Demo Shift Inspection #2 — Walkway & Pallet Audit", 2, 50.0, "fail", 0.89),
        (DEMO_SITES[1]["name"], "Demo Shift Inspection #3 — Cold-Chain Dock Review", 4, 50.0, "fail", 0.58),
        (DEMO_SITES[2]["name"], "Demo Shift Inspection #4 — Structural Rigging Check", 7, 100.0, "pass", 0.91),
    ]

    completed_inspections_seeded = 0
    now = datetime.now(timezone.utc)
    for idx, (s_name, summary_txt, days_ago, pass_rate, finding_status, det_conf) in enumerate(inspection_plans, start=1):
        site_obj = sites_by_name[s_name]
        existing_insp = (
            db.query(Inspection)
            .filter(Inspection.site_id == site_obj.id, Inspection.summary == summary_txt)
            .first()
        )
        if existing_insp:
            completed_inspections_seeded += 1
            continue

        created_ts = now - timedelta(days=days_ago)
        insp = Inspection(
            site_id=site_obj.id,
            user_id=field_user.id,
            status="completed",
            pass_rate=pass_rate,
            summary=summary_txt,
            created_at=created_ts,
            updated_at=created_ts,
        )
        db.add(insp)
        db.flush()

        rel_img = f"demo/{insp.id}/frame_{idx}.jpg"
        abs_img = eff_storage / rel_img
        _ensure_sample_image(abs_img, f"{s_name} #{idx}", violation=(finding_status == "fail"))

        media = Media(
            inspection_id=insp.id,
            site_id=site_obj.id,
            source="inspections",
            type="image",
            path=rel_img,
            annotated_path=rel_img,
            is_annotated=True,
            filename=f"frame_{idx}.jpg",
            mime_type="image/jpeg",
            file_size_bytes=abs_img.stat().st_size,
            uploaded_by=field_user.id,
            quality_flag="passed",
            metadata_json={"source": "seed_demo", "device_type": "Fixed CCTV"},
            created_at=created_ts,
        )
        db.add(media)
        db.flush()

        det_class = "pallet" if idx == 2 else "person"
        det = Detection(
            media_id=media.id,
            site_id=site_obj.id,
            user_id=field_user.id,
            class_name=det_class,
            bbox=[120.0, 80.0, 310.0, 390.0],
            confidence=det_conf,
            zone=DEMO_SITES[(idx - 1) % len(DEMO_SITES)]["zone_name"],
            frame_no=0,
            track_id=idx,
            timestamp_seconds=0.0,
            model_version="yolo11s_best3_demo",
            summary=f"Detected {det_class} at confidence {det_conf:.2f}",
            created_at=created_ts,
        )
        db.add(det)
        db.flush()

        linked_rule = (
            rules_by_name["Demo Emergency Walkway Clearance"]
            if idx == 2
            else rules_by_name["Demo Mandatory Safety Helmet"]
        )
        finding = Finding(
            inspection_id=insp.id,
            site_id=site_obj.id,
            rule_id=linked_rule.id,
            media_id=media.id,
            title=linked_rule.name,
            status=finding_status,
            severity=linked_rule.severity,
            reasoning=(
                f"{summary_txt}: {'Compliance verified.' if finding_status == 'pass' else 'Corrective remediation needed.'}"
            ),
            evidence_ids=[str(det.id)],
            created_at=created_ts,
        )
        db.add(finding)
        db.flush()

        db.add(
            Extraction(
                media_id=media.id,
                field_name="permit_status",
                value="approved" if finding_status == "pass" else "pending_action",
                value_type="enum",
                confidence=0.92 if finding_status == "pass" else 0.72,
                status="approved" if finding_status == "pass" else "pending_review",
                created_at=created_ts,
            )
        )

        rep_file = eff_reports / f"demo_report_{idx}_{site_obj.id}.json"
        rep_file.write_text(
            json.dumps(
                {
                    "inspection_id": str(insp.id),
                    "site_id": str(site_obj.id),
                    "summary": summary_txt,
                    "status": finding_status,
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        db.add(
            Report(
                inspection_id=insp.id,
                site_id=site_obj.id,
                detection_id=det.id,
                generated_by=admin_user.id,
                format="json",
                file_path=str(rep_file),
                status="completed",
                summary=summary_txt,
                policy_reference=linked_rule.policy_ref,
                evidence={"media_id": str(media.id), "detection_id": str(det.id)},
                created_at=created_ts,
            )
        )

        if finding_status == "fail":
            db.add(
                Ticket(
                    finding_id=finding.id,
                    inspection_id=insp.id,
                    site_id=site_obj.id,
                    title=f"Remediate: {linked_rule.name}",
                    description=finding.reasoning,
                    priority="high",
                    status="open",
                    proposed_by_agent=False,
                    created_by=admin_user.id,
                    created_at=created_ts,
                )
            )
            if det_conf < 0.70:
                db.add(
                    Review(
                        item_type="detection",
                        item_id=det.id,
                        inspection_id=insp.id,
                        site_id=site_obj.id,
                        original_value={"class_name": det_class, "confidence": det_conf},
                        corrected_value={"class_name": det_class},
                        action="accepted",
                        reviewer_id=reviewer_user.id,
                        reviewer_notes="Demo review baseline verified",
                        created_at=created_ts,
                    )
                )

        completed_inspections_seeded += 1

    db.commit()
    model_info = verify_trained_models()
    return {
        "company_id": str(company.id),
        "sites_count": db.query(Site).filter(Site.active.is_(True)).count(),
        "users_count": db.query(User).filter(User.is_active.is_(True)).count(),
        "policies_count": db.query(Policy).filter(Policy.is_active.is_(True)).count(),
        "policy_chunks_count": db.query(PolicyChunk).count(),
        "rules_count": db.query(Rule).filter(Rule.is_active.is_(True)).count(),
        "completed_inspections_count": db.query(Inspection)
        .filter(Inspection.status == "completed", Inspection.is_active.is_(True))
        .count(),
        "seeded_inspections": completed_inspections_seeded,
        "trained_models": model_info,
    }


def main() -> None:
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        summary = run_demo_seed(db)
        print("SiteSense Demo Seed Completed:")
        print(json.dumps(summary, indent=2))
    finally:
        db.close()


if __name__ == "__main__":
    main()
