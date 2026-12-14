# harsh changes starts
from functools import lru_cache
from pathlib import Path
from datetime import date
from uuid import uuid4
import re

from sqlalchemy.orm import Session

from app.config.settings import get_settings
from app.core.tracing import trace_span
settings = get_settings()  # harsh changes
from app.models.knowledge_compliance import Policy, PolicyChunk

import sys
for _parent_idx in (2, 3):
    try:
        _candidate = str(Path(__file__).resolve().parents[_parent_idx])
        if _candidate not in sys.path:
            sys.path.insert(0, _candidate)
    except IndexError:
        pass

from genai.ingestion.text_extractor import extract_pdf_text
from genai.ingestion.chunker import create_document_chunks, validate_chunks

@lru_cache(maxsize=1)
def get_embedding_model():
    """Load the embedding model once and reuse it."""
    from genai.embeddings.embedding_services import load_embedding_model
    return load_embedding_model()


class PolicyIngestionService:

    @staticmethod
    def ingest(
        db: Session,
        company_id,
        current_user,
        upload,
        title: str,
        version: str = "1.0",
        effective_date: date | None = None,
        description: str | None = None,
    ):
        saved_path = None
        policy_job = None

        try:
            if company_id is None:
                raise ValueError("The uploader must belong to a company to upload policies.")

            from app.services.job_service import JobService

            if not JobService.has_active_job():
                policy_job = JobService.start_job(
                    db,
                    job_type="policy_ingestion",
                    user_id=getattr(current_user, "id", None),
                    stage="extracting_and_chunking_policy",
                    progress=15,
                    result_payload={
                        "company_id": str(company_id),
                        "title": title,
                        "filename": upload.filename or "policy.pdf",
                    },
                    commit=False,
                )

            original_name = Path(upload.filename or "policy.pdf").name
            if Path(original_name).suffix.lower() != ".pdf":
                raise ValueError("Only PDF policy documents are supported.")

            # Save under a company-specific directory. Never trust the supplied filename.
            safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", original_name)
            storage_root = (
                Path(settings.MEDIA_STORAGE_PATH).resolve()
                / "policies"
                / str(company_id)
            )
            storage_root.mkdir(parents=True, exist_ok=True)

            stored_name = f"{uuid4().hex}_{safe_name}"
            saved_path = storage_root / stored_name

            max_bytes = int(settings.MAX_UPLOAD_SIZE_MB) * 1024 * 1024
            total_bytes = 0

            with saved_path.open("wb") as destination:
                while True:
                    block = upload.file.read(1024 * 1024)
                    if not block:
                        break

                    total_bytes += len(block)
                    if total_bytes > max_bytes:
                        raise ValueError(
                            f"File exceeds the {settings.MAX_UPLOAD_SIZE_MB} MB limit."
                        )

                    destination.write(block)

            if total_bytes == 0:
                raise ValueError("The uploaded file is empty.")

            # Confirm that the uploaded content is actually a PDF.
            with saved_path.open("rb") as source:
                if source.read(5) != b"%PDF-":
                    raise ValueError("The uploaded file is not a valid PDF.")

            # Extract page-level text using the existing project extractor; fall back to scanned PDF OCR.
            with trace_span("ingestion", "ingestion.extract_pdf_text", {"file": original_name}) as ext_span:
                pages = extract_pdf_text(saved_path)
                if not pages or not any(page.get("has_text") for page in pages):
                    try:
                        from app.services.preprocessing_service import PreprocessingService

                        pages = PreprocessingService.extract_scanned_pdf_pages_via_ocr(
                            saved_path, existing_pages=pages
                        )
                    except Exception as ocr_exc:
                        raise ValueError(
                            f"No readable text was found and scanned-PDF OCR fallback failed: {ocr_exc}"
                        )
                if ext_span is not None:
                    ext_span.set_attribute("pages", len(pages or []))
            if not pages or not any(page.get("has_text") for page in pages):
                raise ValueError(
                    "No readable text was found even after scanned-PDF OCR preprocessing."
                )

            policy_id = uuid4()

            document = {
                "document_id": str(policy_id),
                "document_type": "policy",
                "source_file": original_name,
                "pages": pages,
            }

            with trace_span("ingestion", "ingestion.chunk_document") as chunk_span:
                chunks = create_document_chunks(document)
                if chunk_span is not None:
                    chunk_span.set_attribute("chunks", len(chunks or []))
            if not chunks:
                raise ValueError("No text chunks could be generated.")

            validate_chunks(chunks)

            from genai.embeddings.embedding_services import generate_embeddings, build_embedding_records
            with trace_span(
                "model",
                "model.all_minilm_l6_v2_embed",
                {"chunks": len(chunks)},
            ):
                model = get_embedding_model()
                vectors = generate_embeddings(model, chunks)
                records = build_embedding_records(chunks, vectors)

            relative_path = str(
                Path("policies") / str(company_id) / stored_name
            ).replace("\\", "/")

            try:
                from app.services.storage_service import storage_service

                storage_service.upload_local_file(
                    saved_path,
                    relative_path,
                    content_type="application/pdf",
                )
            except Exception:
                pass

            uploader_name = (
                (getattr(current_user, "name", None) or "").strip()
                or f"{getattr(current_user, 'first_name', '') or ''} {getattr(current_user, 'last_name', '') or ''}".strip()
                or getattr(current_user, "email", None)
            ) if current_user is not None else None

            policy = Policy(
                id=policy_id,
                company_id=company_id,
                title=title.strip(),
                version=version.strip(),
                source_file=original_name,
                effective_date=effective_date,
                file_path=relative_path,
                description=description,
                status="active",
                admin_name=uploader_name,
            )

            db.add(policy)
            db.flush()

            policy_chunks = []
            for chunk, record in zip(chunks, records):
                heading = chunk.get("section_heading") or f"Page {chunk['page_number']}"
                policy_chunks.append(
                    PolicyChunk(
                        policy_id=policy_id,
                        chunk_index=chunk["chunk_index"],
                        content=chunk["text"],
                        page_number=chunk["page_number"],
                        section_heading=heading,
                        embedding=record["embedding"],
                        embedding_id=chunk["chunk_id"],
                        metadata_json={
                            "document_id": str(policy_id),
                            "document_type": "policy",
                            "source_file": original_name,
                            "page_number": chunk["page_number"],
                            "section_heading": heading,
                            "character_count": chunk["character_count"],
                            "company_id": str(company_id),
                        },
                    )
                )

            db.add_all(policy_chunks)
            from app.services.audit_service import AuditService

            AuditService.record_event(
                db,
                action="upload_policy",
                entity_type="policy",
                entity_id=policy_id,
                user_id=current_user.id if current_user else None,
                details={
                    "title": title.strip(),
                    "version": version.strip(),
                    "source_file": original_name,
                    "company_id": str(company_id),
                    "chunks_created": len(policy_chunks),
                },
            )
            JobService.complete_job(
                db,
                policy_job,
                result_payload={
                    "policy_id": str(policy_id),
                    "company_id": str(company_id),
                    "filename": original_name,
                    "pages_extracted": len(pages),
                    "chunks_created": len(policy_chunks),
                },
                stage="policy_indexed",
                commit=False,
            )
            db.commit()

            try:
                from agentic.tools.search_policies import clear_retrieval_and_cache

                clear_retrieval_and_cache()
            except Exception:
                pass

            return {
                "policy_id": str(policy_id),
                "company_id": str(company_id),
                "admin_name": uploader_name,
                "title": title,
                "filename": original_name,
                "pages_extracted": len(pages),
                "chunks_created": len(policy_chunks),
                "embedding_dimension": 384,
                "status": "active",
                "message": "Policy uploaded and indexed successfully.",
                "job_id": str(policy_job.id) if policy_job is not None else None,
            }

        except Exception as exc:
            db.rollback()
            if saved_path and saved_path.exists():
                saved_path.unlink(missing_ok=True)
            if policy_job is not None:
                try:
                    from app.services.job_service import JobService

                    JobService.fail_job(
                        db,
                        policy_job,
                        error_message=str(exc),
                        stage="policy_ingestion_failed",
                        commit=True,
                    )
                except Exception:
                    pass
            raise

        finally:
            upload.file.close()
# harsh changes end
