"""Tests for Upload-section document ingestion and 30-day retention cleanup."""

from datetime import datetime, timedelta, timezone
import uuid
import numpy as np
from sqlalchemy import text

from app.db.session import SessionLocal
from app.models.inspections_media import Media
from app.services.document_ingestion_service import DocumentIngestionService
from app.services.storage_service import storage_service


def _ensure_sqlite_document_tables(db):
    # Merged document tables carry is_active (soft-delete); include it so the
    # raw-SQL service queries match the merged schema.
    db.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS document (
                serial_no INTEGER PRIMARY KEY AUTOINCREMENT,
                doc_id VARCHAR NOT NULL UNIQUE,
                site_id VARCHAR,
                title VARCHAR NOT NULL,
                source_file VARCHAR NOT NULL,
                file_path VARCHAR,
                description TEXT,
                effective_date DATE,
                is_active BOOLEAN DEFAULT 1,
                created_at TIMESTAMP,
                deleted_at TIMESTAMP
            )
            """
        )
    )
    db.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS document_chunks (
                serial_no INTEGER PRIMARY KEY AUTOINCREMENT,
                doc_chunk_id VARCHAR,
                doc_id VARCHAR,
                doc_index INTEGER,
                retrieval_score FLOAT DEFAULT 1.0,
                content TEXT,
                page_number INTEGER,
                section_heading VARCHAR,
                embeddings TEXT,
                embedding_id VARCHAR,
                is_active BOOLEAN DEFAULT 1,
                created_at TIMESTAMP,
                deleted_at TIMESTAMP
            )
            """
        )
    )
    # Tables created by an earlier run may lack is_active; add it in place.
    for table in ("document", "document_chunks"):
        cols = {row[1] for row in db.execute(text(f"PRAGMA table_info({table})")).fetchall()}
        if "is_active" not in cols:
            db.execute(text(f"ALTER TABLE {table} ADD COLUMN is_active BOOLEAN DEFAULT 1"))
    db.commit()


def test_upload_document_ingestion_and_30_day_retention(monkeypatch, tmp_path):
    db = SessionLocal()
    try:
        _ensure_sqlite_document_tables(db)
        db.execute(text("DELETE FROM document_chunks"))
        db.execute(text("DELETE FROM document"))
        db.commit()

        sample_file = tmp_path / "site_safety_upload.txt"
        sample_file.write_text(
            "All forklift operators must sound the horn at aisle intersections and maintain 1.2m pedestrian clearance.",
            encoding="utf-8",
        )

        monkeypatch.setattr(storage_service, "get_absolute_path", lambda _path: sample_file)
        monkeypatch.setattr("app.services.document_ingestion_service.get_embedding_model", lambda: object())
        monkeypatch.setattr(
            "genai.embeddings.embedding_services.generate_embeddings",
            lambda _model, chunks: np.ones((len(chunks), 384), dtype=float),
        )

        media = Media(
            id=uuid.uuid4(),
            inspection_id=uuid.uuid4(),
            type="doc",
            path="inspections/mock/site_safety_upload.txt",
            filename="site_safety_upload.txt",
            mime_type="text/plain",
            file_size_bytes=sample_file.stat().st_size,
            metadata_json={},
        )

        result = DocumentIngestionService.ingest_media_document(db=db, media=media)
        assert result["ingested"] is True
        assert result["chunks_created"] >= 1
        assert media.metadata_json.get("document_ingested") is True

        old_ts = datetime.now(timezone.utc) - timedelta(days=31)
        db.execute(
            text(
                """
                INSERT INTO document (doc_id, title, source_file, created_at)
                VALUES ('expired-doc', 'Old Doc', 'old.pdf', :ts)
                """
            ),
            {"ts": old_ts},
        )
        db.execute(
            text(
                """
                INSERT INTO document_chunks (doc_id, doc_index, content, page_number, created_at)
                VALUES ('expired-doc', 1, 'Expired passage', 1, :ts)
                """
            ),
            {"ts": old_ts},
        )
        db.commit()

        cleanup_stats = DocumentIngestionService.cleanup_expired_document_chunks(db)
        assert cleanup_stats["deleted_chunks"] == 1
        assert cleanup_stats["deleted_documents"] == 1

        remaining_fresh = db.execute(
            text("SELECT COUNT(*) FROM document_chunks WHERE doc_id = :doc_id"),
            {"doc_id": str(media.id)},
        ).scalar()
        assert remaining_fresh == result["chunks_created"]
    finally:
        db.execute(text("DELETE FROM document_chunks"))
        db.execute(text("DELETE FROM document"))
        db.commit()
        db.close()


def test_pdf_viewer_rbac_and_admin_only_document_cascade_delete(client, tmp_path):
    """Only supervisor/admin can stream cited PDFs; only admin can delete documents everywhere."""
    from app.core.security import create_access_token, hash_password
    from app.models.inspections_media import Inspection
    from app.models.knowledge_compliance import Policy
    from app.models.users_sites import Company, Site, User

    db = SessionLocal()
    try:
        _ensure_sqlite_document_tables(db)
        db.execute(text("DELETE FROM document_chunks"))
        db.execute(text("DELETE FROM document"))
        db.commit()

        suffix = uuid.uuid4().hex[:6]
        pw = hash_password("SiteSense@2026")
        # Merged policy access is company-scoped: admin/supervisor share the
        # policy's company, the field user belongs to another company.
        company_a = Company(name=f"Doc RBAC Corp A {suffix}", code=f"DRA{suffix.upper()}")
        company_b = Company(name=f"Doc RBAC Corp B {suffix}", code=f"DRB{suffix.upper()}")
        db.add_all([company_a, company_b])
        db.flush()
        admin_u = User(name="Admin Del", email=f"del_adm_{suffix}@s.io", role="admin", password_hash=pw, company_id=company_a.id)
        sup_u = User(name="Sup View", email=f"view_sup_{suffix}@s.io", role="supervisor", password_hash=pw, company_id=company_a.id)
        fld_u = User(name="Field User", email=f"fld_{suffix}@s.io", role="field", password_hash=pw, company_id=company_b.id)
        db.add_all([admin_u, sup_u, fld_u])
        db.flush()

        site = Site(name=f"Policy RBAC Site {suffix}", type="warehouse", location="Bay 1", company_id=company_a.id)
        db.add(site)
        db.flush()

        # Store a fake PDF on storage_service
        pdf_rel = f"policies/{site.id}/test_rbac_{suffix}.pdf"
        abs_pdf = storage_service.resolve_safe_path(pdf_rel)
        abs_pdf.parent.mkdir(parents=True, exist_ok=True)
        abs_pdf.write_bytes(b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF")

        pol = Policy(
            company_id=company_a.id,
            admin_name="Admin Del",
            title=f"Helmet Policy {suffix}",
            version="1.0",
            source_file=f"test_rbac_{suffix}.pdf",
            file_path=pdf_rel,
            status="active",
        )
        db.add(pol)

        doc_id = str(uuid.uuid4())
        doc_rel = f"inspections/mock/uploaded_{suffix}.pdf"
        abs_doc = storage_service.resolve_safe_path(doc_rel)
        abs_doc.parent.mkdir(parents=True, exist_ok=True)
        abs_doc.write_bytes(b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF")

        db.execute(
            text(
                """
                INSERT INTO document (doc_id, site_id, title, source_file, file_path, created_at)
                VALUES (:doc_id, :site_id, 'Uploaded Handbook', :src, :fp, :ts)
                """
            ),
            {
                "doc_id": doc_id,
                "site_id": str(site.id),
                "src": f"uploaded_{suffix}.pdf",
                "fp": doc_rel,
                "ts": datetime.now(timezone.utc),
            },
        )
        db.execute(
            text(
                """
                INSERT INTO document_chunks (doc_id, doc_index, content, page_number, created_at)
                VALUES (:doc_id, 1, 'Safety rule passage', 1, :ts)
                """
            ),
            {"doc_id": doc_id, "ts": datetime.now(timezone.utc)},
        )
        db.commit()

        admin_hdr = {"Authorization": f"Bearer {create_access_token(str(admin_u.id), admin_u.email, 'admin')}"}
        sup_hdr = {"Authorization": f"Bearer {create_access_token(str(sup_u.id), sup_u.email, 'supervisor')}"}
        fld_hdr = {"Authorization": f"Bearer {create_access_token(str(fld_u.id), fld_u.email, 'field')}"}

        # 1. PDF viewer endpoints: unauth -> 401/403, field -> 403.
        # Policy file applies the uploading-admin owner check to ALL callers
        # (consistent with policy detail), so a same-company supervisor is
        # denied while the uploading admin succeeds. Uploaded-document files
        # are tenant-scoped only, so the supervisor succeeds there.
        assert client.get(f"/api/v1/policies/{pol.id}/file").status_code in (401, 403)
        assert client.get(f"/api/v1/policies/{pol.id}/file", headers=fld_hdr).status_code == 403
        assert client.get(f"/api/v1/policies/{pol.id}/file", headers=sup_hdr).status_code == 403
        assert client.get(f"/api/v1/policies/{pol.id}/file", headers=admin_hdr).status_code == 200

        assert client.get(f"/api/v1/policies/documents/{doc_id}/file", headers=fld_hdr).status_code == 403
        assert client.get(f"/api/v1/policies/documents/{doc_id}/file", headers=sup_hdr).status_code == 200
        assert client.get(f"/api/v1/policies/documents/{doc_id}/file", headers=admin_hdr).status_code == 200

        # 2. Delete uploaded document: field & supervisor -> 403, admin -> 200.
        # Merged delete is a soft-delete: rows are archived (is_active=false)
        # and the stored file is preserved.
        assert client.delete(f"/api/v1/policies/documents/{doc_id}", headers=fld_hdr).status_code == 403
        assert client.delete(f"/api/v1/policies/documents/{doc_id}", headers=sup_hdr).status_code == 403
        del_doc_res = client.delete(f"/api/v1/policies/documents/{doc_id}", headers=admin_hdr)
        assert del_doc_res.status_code == 200
        assert abs_doc.exists()
        assert (
            db.execute(
                text("SELECT COUNT(*) FROM document_chunks WHERE doc_id = :d AND is_active"),
                {"d": doc_id},
            ).scalar()
            == 0
        )

        # Clean up test policy file
        client.delete(f"/api/v1/policies/{pol.id}", headers=admin_hdr)
    finally:
        db.execute(text("DELETE FROM document_chunks"))
        db.execute(text("DELETE FROM document"))
        db.commit()
        db.close()


def test_agent_companion_response_when_no_documents_uploaded(monkeypatch):
    """When 0 PDFs/documents exist, policy questions return a concise companion message instead of generic advice."""
    import sys
    from pathlib import Path

    root_dir = Path(__file__).resolve().parent.parent.parent
    if str(root_dir) not in sys.path:
        sys.path.insert(0, str(root_dir))

    from agentic.core import SiteSenseAgent

    monkeypatch.setattr("agentic.core.has_indexed_knowledge_pdfs", lambda: False)
    agent = SiteSenseAgent()
    res = agent.run("what are safety policies", user_role="admin", use_cache=False, log_run=False)

    assert res["route"] == "policy"
    assert res["tools_called"] == []
    answer_low = res["answer"].lower()
    assert "don't have any uploaded documents" in answer_low
    assert "core areas" not in answer_low
    assert "mandatory use of safety helmets" not in answer_low


def test_search_policies_rejects_low_score_and_does_not_hallucinate_on_unrelated_keywords(monkeypatch):
    """Ensure cosine-only retrieval accepts synonyms (>=0.35) and rejects unrelated out-of-scope queries (<0.35)."""
    import sys
    from pathlib import Path

    root_dir = Path(__file__).resolve().parent.parent.parent
    if str(root_dir) not in sys.path:
        sys.path.insert(0, str(root_dir))

    from agentic.tools import search_policies as sp

    monkeypatch.setattr(sp, "has_indexed_knowledge_pdfs", lambda: True)

    # 1. Low cosine similarity (< 0.35) must return found=False (no keyword/SQL hallucination fallback)
    monkeypatch.setattr(
        sp,
        "get_semantic_search",
        lambda: (
            lambda query, top_k=10: [
                {
                    "chunk_id": "c1",
                    "document_id": "d1",
                    "source_type": "policy",
                    "source_file": "PPE_Policy.pdf",
                    "document_title": "PPE Policy",
                    "page_number": 1,
                    "text": "Workers must wear safety helmets in the warehouse.",
                    "similarity": 0.22,
                }
            ]
        ),
    )
    res_low = sp.search_policies("What is the company policy on cryptocurrency mining?")
    assert res_low["found"] is False
    assert "results" not in res_low

    # 2. High cosine similarity synonym match (>= 0.35) must succeed purely on Cosine Similarity
    monkeypatch.setattr(
        sp,
        "get_semantic_search",
        lambda: (
            lambda query, top_k=10: [
                {
                    "chunk_id": "c1",
                    "document_id": "d1",
                    "source_type": "policy",
                    "source_file": "PPE_Policy.pdf",
                    "document_title": "PPE Policy",
                    "page_number": 1,
                    "text": "Workers must wear approved hard hats and protective head gear in operational areas.",
                    "similarity": 0.61,
                }
            ]
        ),
    )
    res_synonym = sp.search_policies("Are employees required to wear head protection?")
    assert res_synonym["found"] is True
    assert res_synonym["results"][0]["retrieval_method"] == "Dense Cosine Similarity (pgvector <=>)"
    assert res_synonym["results"][0]["cosine_similarity"] == 0.61
