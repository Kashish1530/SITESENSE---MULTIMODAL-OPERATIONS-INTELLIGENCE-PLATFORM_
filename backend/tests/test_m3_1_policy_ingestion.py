import io
import uuid
from pathlib import Path

import cv2
import numpy as np
import pymupdf

from app.core.security import hash_password
from app.db.session import SessionLocal
from app.models import PolicyChunk, Site, User
from app.services.policy_ingestion_service import PolicyIngestionService
from app.services.preprocessing_service import PreprocessingService
from agentic.tools import search_policies as sp_tool
from genai.ingestion.chunker import create_document_chunks, extract_section_heading
from genai.ingestion.text_extractor import extract_pdf_text


def test_m3_1_chunker_preserves_source_file_page_and_section_heading():
    doc = {
        "document_id": "POL-TEST-01",
        "document_type": "policy",
        "source_file": "Warehouse_Safety_Policy.pdf",
        "pages": [
            {
                "page_number": 1,
                "text": "# 1. Personal Protective Equipment\nSafety helmets and high-visibility vests are mandatory in all active work zones.",
                "has_text": True,
            },
            {
                "page_number": 2,
                "text": "2.3 Forklift Exclusion Zones\nOnly certified forklift operators may enter loading bay aisles during unloading.",
                "has_text": True,
            },
        ],
    }
    chunks = create_document_chunks(doc)
    assert len(chunks) == 2
    assert chunks[0]["source_file"] == "Warehouse_Safety_Policy.pdf"
    assert chunks[0]["page_number"] == 1
    assert chunks[0]["section_heading"] == "1. Personal Protective Equipment"
    assert chunks[1]["source_file"] == "Warehouse_Safety_Policy.pdf"
    assert chunks[1]["page_number"] == 2
    assert chunks[1]["section_heading"] == "2.3 Forklift Exclusion Zones"


def test_m3_1_policy_ingest_scanned_pdf_stores_section_heading_and_search_returns_full_metadata(tmp_path, monkeypatch):
    # Create an image-only scanned PDF with zero embedded text layer
    img = np.full((320, 900, 3), 255, dtype=np.uint8)
    cv2.putText(img, "2. PPE Helmet Mandate", (40, 90), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (15, 15, 15), 3)
    cv2.putText(img, "Workers must wear helmets in Dock A.", (40, 175), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (20, 20, 20), 2)
    png_path = tmp_path / "scanned_pol.png"
    cv2.imwrite(str(png_path), img)

    pdf_path = tmp_path / "Scanned_PPE_Policy.pdf"
    pdf_doc = pymupdf.open()
    page = pdf_doc.new_page(width=900, height=320)
    page.insert_image(page.rect, filename=str(png_path))
    pdf_doc.save(str(pdf_path))
    pdf_doc.close()

    monkeypatch.setattr(
        PreprocessingService,
        "extract_scanned_pdf_pages_via_ocr",
        staticmethod(
            lambda *a, **kw: [
                {
                    "page_number": 1,
                    "text": "2. PPE Helmet Mandate\nWorkers must wear hard hats and safety helmets in Dock A.",
                    "has_text": True,
                    "ocr_applied": True,
                }
            ]
        ),
    )

    # 1. Verify standalone genai.ingestion.text_extractor triggers scanned-PDF OCR fallback
    extracted = extract_pdf_text(pdf_path)
    assert len(extracted) == 1
    assert extracted[0]["has_text"] is True
    assert "PPE Helmet Mandate" in extracted[0]["text"]

    # 2. Verify PolicyIngestionService persists source_file, page_number, and section_heading
    class _DummyEmbed:
        def encode(self, texts, **kwargs):
            return [[0.02] * 384 for _ in texts]

    monkeypatch.setattr("app.services.policy_ingestion_service.get_embedding_model", lambda: _DummyEmbed())
    monkeypatch.setattr("genai.embeddings.embedding_services.generate_embeddings", lambda model, chunks: [[0.02] * 384 for _ in chunks])
    monkeypatch.setattr("genai.embeddings.embedding_services.build_embedding_records", lambda chunks, vecs: [{"embedding": v} for v in vecs])

    class _FakeUpload:
        def __init__(self, p: Path):
            self.filename = p.name
            self.file = io.BytesIO(p.read_bytes())

    from app.models.users_sites import Company

    with SessionLocal() as db:
        suffix = uuid.uuid4().hex[:6]
        comp = Company(id=uuid.uuid4(), name=f"M31 Co {suffix}", code=f"M31{suffix}".upper())
        admin = User(id=uuid.uuid4(), name="M31 Admin", email=f"m31_{suffix}@sitesense.io", role="admin", company_id=comp.id, password_hash=hash_password("x"))
        # Flush the company first: with FK enforcement on (shared test
        # engine), a single add_all+commit can insert the user row before
        # the company row depending on unit-of-work ordering.
        db.add(comp)
        db.flush()
        db.add(admin)
        db.commit()

        ingest_res = PolicyIngestionService.ingest(
            db=db,
            company_id=comp.id,
            current_user=admin,
            upload=_FakeUpload(pdf_path),
            title="Scanned PPE Policy",
            version="1.0",
        )
        assert ingest_res["chunks_created"] >= 1
        chunk_row = db.query(PolicyChunk).filter(PolicyChunk.policy_id == uuid.UUID(ingest_res["policy_id"])).first()
        assert chunk_row is not None
        assert chunk_row.page_number == 1
        assert chunk_row.section_heading == "2. PPE Helmet Mandate"

    # 3. Verify search_policies exposes source_file, page_number, section, and section_heading
    monkeypatch.setattr(sp_tool, "has_indexed_knowledge_pdfs", lambda: True)
    monkeypatch.setattr(
        sp_tool,
        "get_semantic_search",
        lambda: (
            lambda query, top_k=10: [
                {
                    "chunk_id": "POL-1-P01-C01",
                    "document_id": "doc-uuid-1",
                    "source_type": "policy",
                    "document_type": "policy",
                    "document_title": "Scanned PPE Policy",
                    "source_file": "Scanned_PPE_Policy.pdf",
                    "file_path": "policies/site/Scanned_PPE_Policy.pdf",
                    "page_number": 1,
                    "chunk_index": 1,
                    "section_heading": "2. PPE Helmet Mandate",
                    "text": "Workers must wear hard hats and safety helmets in Dock A.",
                    "similarity": 0.89,
                }
            ]
        ),
    )
    res = sp_tool.search_policies("safety helmet dock rules")
    assert res["found"] is True
    hit = res["results"][0]
    assert hit["source_file"] == "Scanned_PPE_Policy.pdf"
    assert hit["page_number"] == 1
    assert hit["section"] == "2. PPE Helmet Mandate"
    assert hit["section_heading"] == "2. PPE Helmet Mandate"
    assert "2. PPE Helmet Mandate" in hit["citation"]


def test_m3_1_policy_ingest_sets_admin_name(tmp_path, monkeypatch):
    from app.models.knowledge_compliance import Policy
    from app.models.users_sites import Company

    pdf_path = tmp_path / "Admin_Policy.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "1. Site PPE Rule\nHelmets and vests are mandatory.")
    doc.save(str(pdf_path))
    doc.close()

    class _DummyEmbed:
        def encode(self, texts, **kwargs):
            return [[0.03] * 384 for _ in texts]

    monkeypatch.setattr("app.services.policy_ingestion_service.get_embedding_model", lambda: _DummyEmbed())
    monkeypatch.setattr("genai.embeddings.embedding_services.generate_embeddings", lambda model, chunks: [[0.03] * 384 for _ in chunks])
    monkeypatch.setattr("genai.embeddings.embedding_services.build_embedding_records", lambda chunks, vecs: [{"embedding": v} for v in vecs])

    class _FakeUpload:
        def __init__(self, p: Path):
            self.filename = p.name
            self.file = io.BytesIO(p.read_bytes())

    with SessionLocal() as db:
        suffix = uuid.uuid4().hex[:6]
        comp = Company(id=uuid.uuid4(), name=f"KS Test {suffix}", code=f"KST{suffix}".upper())
        admin = User(
            id=uuid.uuid4(),
            name="Kashish Sharma",
            email=f"kashish_{suffix}@sitesense.io",
            role="admin",
            company_id=comp.id,
            password_hash=hash_password("x"),
        )
        db.add(comp)
        db.flush()
        admin.company = comp
        db.add(admin)
        db.commit()

        res = PolicyIngestionService.ingest(
            db=db,
            company_id=comp.id,
            current_user=admin,
            upload=_FakeUpload(pdf_path),
            title="KS Safety Policy",
            version="1.0",
        )
        assert res["admin_name"] == "Kashish Sharma"
        pol = db.query(Policy).filter(Policy.id == uuid.UUID(res["policy_id"])).first()
        assert pol is not None
        assert pol.admin_name == "Kashish Sharma"

