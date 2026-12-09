"""Ingestion and 30-day retention service for documents uploaded via the Upload section."""

from datetime import datetime, timedelta, timezone
import logging
from pathlib import Path
import sys
import time
from typing import Any, Dict, List, Optional
import uuid
import xml.etree.ElementTree as ET
import zipfile

from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

from app.config.settings import get_settings
from app.core.tracing import trace_span
from app.models.inspections_media import Media
from app.services.policy_ingestion_service import get_embedding_model
from app.services.storage_service import storage_service

logger = logging.getLogger("app.document_ingestion")

for _parent_idx in (2, 3):
    try:
        _candidate = str(Path(__file__).resolve().parents[_parent_idx])
        if _candidate not in sys.path:
            sys.path.insert(0, _candidate)
    except IndexError:
        pass

from genai.ingestion.chunker import create_document_chunks, validate_chunks
from genai.ingestion.text_extractor import extract_pdf_text

RETENTION_DAYS = get_settings().DOCUMENT_RETENTION_DAYS
INGESTIBLE_DOC_EXTENSIONS = {
    ".pdf",
    ".docx",
    ".xlsx",
    ".xlsm",
    ".xls",
    ".csv",
    ".tsv",
    ".txt",
    ".md",
    ".json",
    ".log",
}


def _extract_docx_text(file_path: Path) -> str:
    """Extract paragraph text from a .docx archive via standard-library XML parsing."""
    with zipfile.ZipFile(file_path, "r") as zf:
        if "word/document.xml" not in zf.namelist():
            return ""
        xml_bytes = zf.read("word/document.xml")
    root = ET.fromstring(xml_bytes)
    paragraphs: List[str] = []
    for para in root.iter():
        if para.tag.endswith("}p"):
            runs = [node.text for node in para.iter() if node.tag.endswith("}t") and node.text]
            line = "".join(runs).strip()
            if line:
                paragraphs.append(line)
    return "\n".join(paragraphs).strip()


def _extract_xlsx_pages(file_path: Path) -> List[Dict[str, Any]]:
    """Extract readable sheet/row text from .xlsx/.xlsm without external dependencies."""
    with zipfile.ZipFile(file_path, "r") as zf:
        names = set(zf.namelist())
        shared_strings: List[str] = []
        if "xl/sharedStrings.xml" in names:
            ss_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in ss_root:
                if si.tag.endswith("}si"):
                    parts = [n.text for n in si.iter() if n.tag.endswith("}t") and n.text]
                    shared_strings.append("".join(parts))

        sheet_files = sorted(
            n for n in names if n.startswith("xl/worksheets/sheet") and n.endswith(".xml")
        )
        pages: List[Dict[str, Any]] = []
        for idx, sheet_name in enumerate(sheet_files, start=1):
            sh_root = ET.fromstring(zf.read(sheet_name))
            row_lines: List[str] = []
            for row in sh_root.iter():
                if not row.tag.endswith("}row"):
                    continue
                vals: List[str] = []
                for cell in row:
                    if not cell.tag.endswith("}c"):
                        continue
                    cell_type = cell.attrib.get("t", "")
                    text_val = ""
                    if cell_type == "inlineStr":
                        text_val = "".join(
                            n.text for n in cell.iter() if n.tag.endswith("}t") and n.text
                        )
                    else:
                        v_node = next((n for n in cell if n.tag.endswith("}v")), None)
                        if v_node is not None and v_node.text is not None:
                            raw_v = v_node.text.strip()
                            if cell_type == "s" and raw_v.isdigit():
                                s_idx = int(raw_v)
                                text_val = shared_strings[s_idx] if s_idx < len(shared_strings) else raw_v
                            else:
                                text_val = raw_v
                    if text_val.strip():
                        vals.append(text_val.strip())
                if vals:
                    row_lines.append(" | ".join(vals))
            sheet_text = "\n".join(row_lines).strip()
            if sheet_text:
                pages.append({"page_number": idx, "text": sheet_text, "has_text": True})
        return pages


def _extract_pages_for_file(file_path: Path) -> List[Dict[str, Any]]:
    """Extract page-level text from PDF, DOCX, Excel, or plain-text documents."""
    suffix = file_path.suffix.lower()
    if suffix == ".pdf":
        pages = extract_pdf_text(file_path)
        if pages and all(p.get("has_text") for p in pages):
            return pages

        try:
            import pymupdf

            doc = pymupdf.open(str(file_path))
            fitz_pages: List[Dict[str, Any]] = []
            for idx in range(len(doc)):
                txt = (doc[idx].get_text() or "").strip()
                fitz_pages.append({
                    "page_number": idx + 1,
                    "text": txt,
                    "has_text": bool(txt),
                })
            doc.close()

            if fitz_pages and all(p.get("has_text") for p in fitz_pages):
                return fitz_pages

            from app.services.preprocessing_service import PreprocessingService

            ocr_pages = PreprocessingService.extract_scanned_pdf_pages_via_ocr(
                file_path, existing_pages=fitz_pages or pages
            )
            return ocr_pages
        except Exception as exc:
            logger.warning(f"PyMuPDF / scanned-PDF OCR fallback failed for {file_path.name}: {exc}")
            return pages or []

    if suffix == ".docx":
        try:
            docx_text = _extract_docx_text(file_path)
            if not docx_text:
                return []
            return [{"page_number": 1, "text": docx_text, "has_text": True}]
        except Exception as exc:
            logger.warning(f"DOCX extraction failed for {file_path.name}: {exc}")
            return []

    if suffix in {".xlsx", ".xlsm"}:
        try:
            return _extract_xlsx_pages(file_path)
        except Exception as exc:
            logger.warning(f"XLSX extraction failed for {file_path.name}: {exc}")
            return []

    if suffix == ".xls":
        try:
            import pandas as pd

            sheets = pd.read_excel(file_path, sheet_name=None)
            pages: List[Dict[str, Any]] = []
            for idx, (sheet_name, df) in enumerate(sheets.items(), start=1):
                txt = df.dropna(how="all").to_csv(index=False).strip()
                if txt:
                    pages.append({"page_number": idx, "text": f"[{sheet_name}]\n{txt}", "has_text": True})
            return pages
        except Exception as exc:
            logger.warning(f"XLS extraction skipped for {file_path.name}: {exc}")
            return []

    if suffix in {".txt", ".md", ".csv", ".tsv", ".json", ".log"}:
        raw_text = file_path.read_text(encoding="utf-8", errors="ignore").strip()
        if not raw_text:
            return []
        return [{"page_number": 1, "text": raw_text, "has_text": True}]

    return []


class DocumentIngestionService:
    """Manages ingestion into `document`/`document_chunks` and 30-day automatic expiration."""

    @staticmethod
    def _clear_retrieval_cache() -> None:
        try:
            from agentic.tools.search_policies import clear_retrieval_and_cache

            clear_retrieval_and_cache()
        except Exception:
            pass

    @classmethod
    def delete_document_everywhere(
        cls,
        db: Session,
        doc_id: str,
    ) -> Dict[str, Any]:
        """Delete an uploaded document row, its chunks, matching Media row, storage/MinIO files, and caches."""
        bind = db.get_bind()
        inspector = inspect(bind)
        paths_to_delete: List[str] = []
        deleted_chunks = 0
        deleted_docs = 0
        deleted_media = False

        if inspector.has_table("document"):
            doc_row = db.execute(
                text("SELECT file_path FROM document WHERE doc_id = :doc_id"),
                {"doc_id": doc_id},
            ).mappings().first()
            if doc_row and doc_row.get("file_path"):
                paths_to_delete.append(str(doc_row["file_path"]))

        media_obj = None
        try:
            media_uuid = uuid.UUID(str(doc_id))
            media_obj = db.query(Media).filter(Media.id == media_uuid).first()
        except Exception:
            media_obj = None

        if media_obj is None and paths_to_delete:
            media_obj = db.query(Media).filter(Media.path == paths_to_delete[0]).first()

        if media_obj is not None:
            if media_obj.path:
                paths_to_delete.append(media_obj.path)
            if media_obj.annotated_path:
                paths_to_delete.append(media_obj.annotated_path)

        if inspector.has_table("document_chunks"):
            chunk_res = db.execute(
                text("DELETE FROM document_chunks WHERE doc_id = :doc_id"),
                {"doc_id": doc_id},
            )
            deleted_chunks = int(chunk_res.rowcount or 0)

        if inspector.has_table("document"):
            doc_del = db.execute(
                text("DELETE FROM document WHERE doc_id = :doc_id"),
                {"doc_id": doc_id},
            )
            deleted_docs = int(doc_del.rowcount or 0)

        if media_obj is not None:
            db.delete(media_obj)
            deleted_media = True

        if not (deleted_chunks or deleted_docs or deleted_media):
            return {"found": False, "deleted_chunks": 0, "deleted_documents": 0, "deleted_media": False}

        db.commit()

        for rel_path in set(p for p in paths_to_delete if p):
            try:
                storage_service.delete_file(rel_path)
            except Exception as exc:
                logger.warning(f"Could not delete storage object '{rel_path}': {exc}")

        cls._clear_retrieval_cache()
        return {
            "found": True,
            "deleted_chunks": deleted_chunks,
            "deleted_documents": deleted_docs,
            "deleted_media": deleted_media,
        }

    @classmethod
    def cleanup_expired_document_chunks(
        cls,
        db: Session,
        retention_days: Optional[int] = None,
    ) -> Dict[str, int]:
        """Delete `document_chunks` (and orphaned `document` rows + storage files) older than `retention_days`."""
        if retention_days is None:
            retention_days = get_settings().DOCUMENT_RETENTION_DAYS
        try:
            bind = db.get_bind()
            inspector = inspect(bind)
            if not inspector.has_table("document_chunks") or not inspector.has_table("document"):
                return {"deleted_chunks": 0, "deleted_documents": 0}

            cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)

            expired_paths = [
                str(r[0])
                for r in db.execute(
                    text("SELECT file_path FROM document WHERE created_at < :cutoff AND file_path IS NOT NULL"),
                    {"cutoff": cutoff},
                ).fetchall()
                if r[0]
            ]

            chunk_res = db.execute(
                text("DELETE FROM document_chunks WHERE created_at < :cutoff"),
                {"cutoff": cutoff},
            )
            deleted_chunks = int(chunk_res.rowcount or 0)

            doc_res = db.execute(
                text(
                    """
                    DELETE FROM document
                    WHERE created_at < :cutoff
                      AND NOT EXISTS (
                          SELECT 1 FROM document_chunks WHERE document_chunks.doc_id = document.doc_id
                      )
                    """
                ),
                {"cutoff": cutoff},
            )
            deleted_documents = int(doc_res.rowcount or 0)

            if deleted_chunks or deleted_documents:
                db.commit()
                for rel_path in set(expired_paths):
                    try:
                        storage_service.delete_file(rel_path)
                    except Exception:
                        pass
                cls._clear_retrieval_cache()
                logger.info(
                    f"30-day retention cleanup removed {deleted_chunks} document_chunks and {deleted_documents} document rows."
                )
            return {
                "deleted_chunks": deleted_chunks,
                "deleted_documents": deleted_documents,
            }
        except Exception as exc:
            db.rollback()
            logger.warning(f"Expired document_chunks cleanup skipped/failed: {exc}")
            return {"deleted_chunks": 0, "deleted_documents": 0}

    @classmethod
    def ingest_media_document(
        cls,
        db: Session,
        media: Media,
        site_id: Optional[uuid.UUID] = None,
        run_cleanup: bool = True,
        defer_refresh: bool = False,
        is_new_media: bool = False,
    ) -> Dict[str, Any]:
        """Extract text, chunk, embed, and store an uploaded document in `document` & `document_chunks`."""
        if run_cleanup:
            cls.cleanup_expired_document_chunks(db)

        bind = db.get_bind()
        inspector = inspect(bind)
        if not inspector.has_table("document_chunks") or not inspector.has_table("document"):
            return {"ingested": False, "reason": "document tables not present", "chunks_created": 0}

        filename = media.filename or Path(media.path or "document").name
        suffix = Path(filename).suffix.lower()
        if suffix not in INGESTIBLE_DOC_EXTENSIONS:
            return {"ingested": False, "reason": f"unsupported extension '{suffix}'", "chunks_created": 0}

        abs_path = storage_service.get_absolute_path(media.path)
        if not abs_path.exists():
            raise FileNotFoundError(f"Uploaded file not found on disk: {abs_path}")

        with trace_span(
            "ingestion",
            "ingestion.extract_document_pages",
            {"file": filename},
        ) as ext_span:
            pages = _extract_pages_for_file(abs_path)
            if ext_span is not None:
                ext_span.set_attribute("pages", len(pages or []))
        if not pages or not any(p.get("has_text") for p in pages):
            return {"ingested": False, "reason": "no readable text found", "chunks_created": 0}

        doc_id = str(media.id)
        document_payload = {
            "document_id": doc_id,
            "document_type": "document",
            "source_file": filename,
            "pages": pages,
        }

        with trace_span("ingestion", "ingestion.chunk_document") as chunk_span:
            chunks = create_document_chunks(document_payload)
            if chunk_span is not None:
                chunk_span.set_attribute("chunks", len(chunks or []))
        if not chunks:
            return {"ingested": False, "reason": "no chunks generated", "chunks_created": 0}

        validate_chunks(chunks)

        from genai.caching.cache_manager import cache_manager as _doc_cache
        from genai.embeddings.embedding_services import generate_embeddings

        chunk_corpus_text = "\n".join(c.get("text", "") for c in chunks)
        embed_cache_key = f"doc_embed:{_doc_cache.hash_document_content(chunk_corpus_text)}"
        vectors = None
        with trace_span("cache", "cache.embedding_lookup") as ecache_span:
            emb_hit, cached_vecs = _doc_cache.get_document(embed_cache_key)
            if ecache_span is not None:
                ecache_span.set_attribute("hit", bool(emb_hit))
            if emb_hit and isinstance(cached_vecs, dict) and isinstance(cached_vecs.get("vectors"), list):
                import numpy as _np

                vectors = _np.array(cached_vecs["vectors"], dtype=_np.float32)

        if vectors is None:
            t_emb = time.perf_counter()
            with trace_span(
                "model",
                "model.all_minilm_l6_v2_embed",
                {"chunks": len(chunks)},
            ):
                model = get_embedding_model()
                vectors = generate_embeddings(model, chunks)
            _doc_cache.put_document(
                embed_cache_key,
                {"vectors": vectors.tolist()},
                cost=0.0,
                latency=max(0.01, time.perf_counter() - t_emb),
            )

        now_utc = datetime.now(timezone.utc)
        dialect_name = bind.dialect.name if bind is not None else ""

        if not is_new_media:
            db.execute(text("DELETE FROM document_chunks WHERE doc_id = :doc_id"), {"doc_id": doc_id})
            db.execute(text("DELETE FROM document WHERE doc_id = :doc_id"), {"doc_id": doc_id})

        db.execute(
            text(
                """
                INSERT INTO document (
                    doc_id, site_id, title, source_file, file_path, description, created_at
                )
                VALUES (
                    :doc_id, :site_id, :title, :source_file, :file_path, :description, :created_at
                )
                """
            ),
            {
                "doc_id": doc_id,
                "site_id": site_id,
                "title": Path(filename).stem.replace("_", " "),
                "source_file": filename,
                "file_path": media.path,
                "description": f"Uploaded via Upload section (media_id={media.id}, auto-expires after {RETENTION_DAYS} days)",
                "created_at": now_utc,
            },
        )

        is_postgres = "postgres" in dialect_name.lower()
        insert_chunk_sql = (
            """
            INSERT INTO document_chunks (
                doc_id, doc_index, retrieval_score, content, page_number,
                section_heading, embeddings, embedding_id, created_at
            )
            VALUES (
                :doc_id, :doc_index, :retrieval_score, :content, :page_number,
                :section_heading, CAST(:embeddings AS vector), :embedding_id, :created_at
            )
            """
            if is_postgres
            else """
            INSERT INTO document_chunks (
                doc_id, doc_index, retrieval_score, content, page_number,
                section_heading, embeddings, embedding_id, created_at
            )
            VALUES (
                :doc_id, :doc_index, :retrieval_score, :content, :page_number,
                :section_heading, :embeddings, :embedding_id, :created_at
            )
            """
        )

        for seq_idx, (chunk, vector) in enumerate(zip(chunks, vectors), start=1):
            vec_str = "[" + ",".join(str(float(x)) for x in vector.tolist()) + "]"
            db.execute(
                text(insert_chunk_sql),
                {
                    "doc_id": doc_id,
                    "doc_index": seq_idx,
                    "retrieval_score": 1.0,
                    "content": chunk["text"],
                    "page_number": chunk["page_number"],
                    "section_heading": chunk.get("section_heading") or f"Page {chunk['page_number']}",
                    "embeddings": vec_str,
                    "embedding_id": chunk["chunk_id"],
                    "created_at": now_utc,
                },
            )

        extraction_summary: Dict[str, Any] = {}
        if inspector.has_table("extractions"):
            full_text = "\n".join(str(p.get("text") or "") for p in pages if p.get("has_text")).strip()
            low_t = full_text.lower()
            if any(
                kw in low_t
                for kw in ("delivery note", "work permit", "invoice", "bill of lading", "inspection checklist", "safety signoff")
            ):
                try:
                    import os
                    from genai.extraction.document_extractor import DocumentExtractor

                    extractor = DocumentExtractor()
                    ext_res = extractor.extract_from_text(
                        full_text,
                        use_llm=bool(get_settings().GROQ_API_KEY and not os.getenv("PYTEST_CURRENT_TEST")),
                    )
                    if ext_res.get("success"):
                        saved_stats = extractor.save_to_db(db, media.id, ext_res)
                        extraction_summary = {
                            "extracted_fields_count": saved_stats["total_saved"],
                            "auto_approved_fields_count": saved_stats["auto_approved_fields"],
                            "review_queue_fields_count": saved_stats["queued_for_review"],
                            "extraction_auto_approved": bool(ext_res.get("auto_approved")),
                            "low_confidence_fields": ext_res.get("low_confidence_fields", []),
                        }
                except Exception as ext_exc:
                    logger.warning(f"Structured extraction skipped for '{filename}': {ext_exc}")

        retention_days = get_settings().DOCUMENT_RETENTION_DAYS
        meta = dict(media.metadata_json) if isinstance(media.metadata_json, dict) else {}
        meta.update({
            "document_ingested": True,
            "doc_id": doc_id,
            "chunks_created": len(chunks),
            "pages_extracted": len(pages),
            "retention_days": retention_days,
            "expires_at": (now_utc + timedelta(days=retention_days)).isoformat(),
            **extraction_summary,
        })
        media.metadata_json = meta
        db.commit()

        if not defer_refresh:
            try:
                from agentic.tools.search_policies import refresh_hybrid_search

                refresh_hybrid_search()
            except Exception:
                pass

        logger.info(
            f"Ingested uploaded document '{filename}' (doc_id={doc_id}) into {len(chunks)} document_chunks."
        )
        return {
            "ingested": True,
            "doc_id": doc_id,
            "filename": filename,
            "pages_extracted": len(pages),
            "chunks_created": len(chunks),
            "retention_days": retention_days,
            **extraction_summary,
        }
