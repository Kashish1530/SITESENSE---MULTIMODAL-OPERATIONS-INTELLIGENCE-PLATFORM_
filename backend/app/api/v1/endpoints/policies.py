from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api.deps import (
    RoleChecker,
    _resolve_user_company_id as _deps_resolve_user_company_id,
    get_current_user,
    get_db,
    get_download_user,
    limit_upload_requests,
    require_admin,
    require_policy_uploader,
)
from app.config.settings import get_settings
from app.models.inspections_media import Inspection, Media
from app.models.knowledge_compliance import Policy, PolicyChunk, Rule
from app.models.users_sites import Site, User
from app.services.document_ingestion_service import DocumentIngestionService
from app.services.policy_ingestion_service import PolicyIngestionService
from app.services.site_service import SiteService
from app.services.storage_service import storage_service

router = APIRouter()
require_pdf_viewer = RoleChecker(["admin", "super_admin", "supervisor"])


def _scope_policy_query(db: Session, query, current_user: User):
    """Restrict Policy rows to active policies in the caller's company."""
    query = query.filter(Policy.is_active.is_(True))
    role_low = (current_user.role or "").strip().lower()
    if role_low == "super_admin":
        return query

    company_id = SiteService._resolve_user_company_id(db, current_user)
    if company_id is not None:
        query = query.filter(Policy.company_id == company_id)
    else:
        query = query.filter(False)  # fail closed: unresolved company sees nothing

    return query


def _get_authorized_policy(db: Session, policy_id: uuid.UUID, current_user: User) -> Policy:
    """Fetch an active policy by ID and enforce tenant company clearance."""
    policy = (
        db.query(Policy)
        .filter(Policy.id == policy_id, Policy.is_active.is_(True))
        .first()
    )
    if not policy:
        raise HTTPException(status_code=404, detail="Policy document not found.")

    role_low = (current_user.role or "").strip().lower()
    if role_low == "super_admin":
        return policy

    caller_company_id = SiteService._resolve_user_company_id(db, current_user)
    policy_company_id = policy.company_id

    # Company must match with BOTH sides non-NULL (super_admin handled above).
    if caller_company_id is None or policy_company_id is None or policy_company_id != caller_company_id:
        raise HTTPException(
            status_code=403,
            detail="Access denied: policy belongs to another company.",
        )

    return policy


class PolicySummaryResponse(BaseModel):
    id: uuid.UUID
    title: str
    version: str
    source_file: str
    effective_date: Optional[str] = None
    description: Optional[str] = None
    status: str
    is_active: bool = True
    chunks_count: int = 0
    company_id: Optional[uuid.UUID] = None
    admin_name: Optional[str] = None
    file_path: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


def _is_admin_user(user: User) -> bool:
    return (getattr(user, "role", "") or "").strip().lower() in {"admin", "super_admin"}


def _admin_display_name(user: User) -> str:
    return (
        getattr(user, "full_name", None)
        or getattr(user, "name", None)
        or getattr(user, "email", "")
        or ""
    ).strip()


def _require_policy_owner(policy: Policy, current_user: User, db: Optional[Session] = None) -> None:
    role_low = (getattr(current_user, "role", "") or "").strip().lower()
    if role_low == "super_admin":
        return
    # Company match first: both sides must be non-NULL and equal.
    if db is not None:
        user_company_id = SiteService._resolve_user_company_id(db, current_user)
    else:
        user_company_id = getattr(current_user, "company_id", None)
    if user_company_id is None or policy.company_id is None or policy.company_id != user_company_id:
        raise HTTPException(
            status_code=403,
            detail="Only the administrator who uploaded this policy document can access it.",
        )
    if not _is_admin_user(current_user):
        raise HTTPException(
            status_code=403,
            detail="Only the administrator who uploaded this policy document can access it.",
        )
    if (policy.admin_name or "").strip() != _admin_display_name(current_user):
        raise HTTPException(
            status_code=403,
            detail="Only the administrator who uploaded this policy document can access it.",
        )


def _authorize_uploaded_document(db: Session, doc_row, doc_id: str, current_user: User) -> None:
    """Tenant-check an uploaded `document` row (GET file/content, DELETE).

    Company linkage is resolved via the document's site, a linked policy, or
    the originating media/inspection. No linkage (or a NULL caller company)
    denies access for everyone except super_admin.
    """
    role_low = (getattr(current_user, "role", "") or "").strip().lower()
    if role_low == "super_admin":
        return
    caller_company_id = SiteService._resolve_user_company_id(db, current_user) or _deps_resolve_user_company_id(
        db, current_user
    )
    target_company_id = None

    def _company_for_site(site_value) -> Optional[uuid.UUID]:
        if not site_value:
            return None
        try:
            site_uuid = site_value if isinstance(site_value, uuid.UUID) else uuid.UUID(str(site_value))
        except Exception:
            return None
        return db.query(Site.company_id).filter(Site.id == site_uuid).scalar()

    row_company = None
    try:
        row_company = doc_row.get("company_id") if hasattr(doc_row, "get") else None
    except Exception:
        row_company = None
    if row_company:
        try:
            target_company_id = row_company if isinstance(row_company, uuid.UUID) else uuid.UUID(str(row_company))
        except Exception:
            target_company_id = None
    if target_company_id is None:
        try:
            site_value = doc_row.get("site_id") if hasattr(doc_row, "get") else None
        except Exception:
            site_value = None
        target_company_id = _company_for_site(site_value)
    if target_company_id is None:
        try:
            doc_uuid = uuid.UUID(str(doc_id))
        except Exception:
            doc_uuid = None
        if doc_uuid is not None:
            policy = db.query(Policy).filter(Policy.id == doc_uuid).first()
            if policy is not None and policy.company_id is not None:
                target_company_id = policy.company_id
            if target_company_id is None:
                media = db.query(Media).filter(Media.id == doc_uuid).first()
                if media is not None:
                    target_company_id = _company_for_site(getattr(media, "site_id", None))
                    if target_company_id is None and media.inspection_id is not None:
                        insp_site = (
                            db.query(Inspection.site_id)
                            .filter(Inspection.id == media.inspection_id)
                            .scalar()
                        )
                        target_company_id = _company_for_site(insp_site)
    if caller_company_id is None or target_company_id is None or target_company_id != caller_company_id:
        raise HTTPException(
            status_code=403,
            detail="Access denied: document belongs to another company.",
        )


@router.get(
    "",
    response_model=Dict[str, Any],
    summary="List Operational Policies",
    description="Returns operational policy documents uploaded by the current administrator.",
)
def list_policies(
    q: Optional[str] = Query(None, description="Optional search query across title, source file, or description"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """List operational policy documents uploaded by the current admin, within their company/site scope."""
    if not _is_admin_user(current_user):
        return {"items": [], "total": 0, "limit": limit, "offset": offset}

    owner_name = _admin_display_name(current_user)
    base_filter = [Policy.admin_name == owner_name]
    user_company_id = getattr(current_user, "company_id", None)
    if user_company_id is not None:
        base_filter.append(Policy.company_id == user_company_id)
    if q and q.strip():
        term = f"%{q.strip()}%"
        base_filter.append(
            (Policy.title.ilike(term))
            | (Policy.source_file.ilike(term))
            | (Policy.description.ilike(term))
        )

    chunks_count_subq = (
        db.query(func.count(PolicyChunk.id))
        .filter(PolicyChunk.policy_id == Policy.id)
        .correlate(Policy)
        .scalar_subquery()
        .label("chunks_count")
    )

    rows = (
        _scope_policy_query(
            db, db.query(Policy, chunks_count_subq).filter(*base_filter), current_user
        )
        .order_by(Policy.created_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )

    if offset == 0 and len(rows) < limit:
        total = len(rows)
    else:
        total = _scope_policy_query(
            db, db.query(func.count(Policy.id)).filter(*base_filter), current_user
        ).scalar() or 0

    items: List[Dict[str, Any]] = [
        PolicySummaryResponse(
            id=p.id,
            title=p.title,
            version=p.version,
            source_file=p.source_file,
            effective_date=p.effective_date.isoformat() if p.effective_date else None,
            description=p.description,
            status=p.status,
            is_active=bool(p.is_active if p.is_active is not None else True),
            chunks_count=int(chunks_count or 0),
            company_id=p.company_id,
            admin_name=p.admin_name,
            file_path=p.file_path,
        ).model_dump(mode="json")
        for p, chunks_count in rows
    ]

    return {"items": items, "total": total, "limit": limit, "offset": offset}


@router.get(
    "/documents/{doc_id}/file",
    response_class=FileResponse,
    summary="Stream Uploaded Document PDF",
    description="Streams the physical PDF for an uploaded document stored in the `document` table. Restricted to Supervisors and Administrators.",
)
def get_uploaded_document_file(
    doc_id: str,
    viewer: User = Depends(require_pdf_viewer),
    db: Session = Depends(get_db),
) -> FileResponse:
    from pathlib import Path
    from sqlalchemy import text

    cutoff = datetime.now(timezone.utc) - timedelta(days=30)
    row = db.execute(
        text(
            """
            SELECT doc_id, title, source_file, file_path, site_id
            FROM document
            WHERE doc_id = :doc_id
              AND is_active = true
              AND created_at >= :cutoff
            """
        ),
        {"doc_id": doc_id, "cutoff": cutoff},
    ).mappings().first()

    if not row or not row.get("file_path"):
        raise HTTPException(status_code=404, detail="Uploaded document file not found or expired.")
    _authorize_uploaded_document(db, row, doc_id, viewer)

    try:
        full_path = storage_service.get_absolute_path(str(row["file_path"]))
    except Exception:
        raise HTTPException(status_code=404, detail="Physical document file missing in storage.")

    return FileResponse(
        path=full_path,
        filename=Path(row.get("source_file") or "document.pdf").name,
        media_type="application/pdf",
        content_disposition_type="inline",
    )


@router.get(
    "/documents/{doc_id}/content",
    summary="Get Uploaded Document Chunk Content",
    description="Returns extracted chunks for an uploaded document in `document` / `document_chunks`. Restricted to Supervisors and Administrators.",
)
def get_uploaded_document_content(
    doc_id: str,
    viewer: User = Depends(require_pdf_viewer),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    from sqlalchemy import text

    cutoff = datetime.now(timezone.utc) - timedelta(days=30)
    doc = db.execute(
        text(
            """
            SELECT doc_id, title, source_file, description, created_at, site_id
            FROM document
            WHERE doc_id = :doc_id
              AND is_active = true
              AND created_at >= :cutoff
            """
        ),
        {"doc_id": doc_id, "cutoff": cutoff},
    ).mappings().first()
    if not doc:
        raise HTTPException(status_code=404, detail="Uploaded document not found or expired.")
    _authorize_uploaded_document(db, doc, doc_id, viewer)

    chunks = db.execute(
        text(
            """
            SELECT doc_index, page_number, section_heading, content
            FROM document_chunks
            WHERE doc_id = :doc_id
              AND is_active = true
              AND created_at >= :cutoff
            ORDER BY page_number ASC, doc_index ASC
            """
        ),
        {"doc_id": doc_id, "cutoff": cutoff},
    ).mappings().all()

    sections = [
        {
            "heading": c.get("section_heading") or f"Section {c.get('doc_index') or idx + 1}",
            "page": c.get("page_number") or 1,
            "text": c.get("content") or "",
        }
        for idx, c in enumerate(chunks)
    ]
    full_text = "\n\n".join([f"### {s['heading']} (Page {s['page']})\n{s['text']}" for s in sections])
    return {
        "id": doc["doc_id"],
        "title": doc["title"],
        "source_file": doc["source_file"],
        "description": doc.get("description"),
        "sections": sections,
        "full_text": full_text,
    }


@router.delete(
    "/documents/{doc_id}",
    summary="Delete an Uploaded Document",
    description="Archives an uploaded document and chunks by marking them inactive while preserving database rows and stored files. Restricted to Administrators.",
)
def delete_uploaded_document(
    doc_id: str,
    admin_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    from sqlalchemy import text

    doc_row = db.execute(
        text("SELECT doc_id, site_id FROM document WHERE doc_id = :doc_id AND is_active = true"),
        {"doc_id": doc_id},
    ).mappings().first()
    if not doc_row:
        raise HTTPException(status_code=404, detail="Uploaded document not found.")
    _authorize_uploaded_document(db, doc_row, doc_id, admin_user)
    db.execute(
        text("UPDATE document_chunks SET is_active = false WHERE doc_id = :doc_id"),
        {"doc_id": doc_id},
    )
    db.execute(
        text("UPDATE document SET is_active = false WHERE doc_id = :doc_id"),
        {"doc_id": doc_id},
    )
    db.commit()
    res = {"found": True, "soft_deleted": True, "is_active": False}
    return {
        "success": True,
        "message": "Uploaded document and chunks were archived; database rows and stored files were preserved.",
        "deleted_id": doc_id,
        **res,
    }


@router.get(
    "/{policy_id}",
    summary="Get Policy Details",
    description="Returns detailed metadata and chunk counts for a specific policy document.",
)
def get_policy(
    policy_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    policy = _get_authorized_policy(db, policy_id, current_user)
    _require_policy_owner(policy, current_user, db)

    chunks_count = db.query(func.count(PolicyChunk.id)).filter(PolicyChunk.policy_id == policy_id).scalar() or 0

    return PolicySummaryResponse(
        id=policy.id,
        title=policy.title,
        version=policy.version,
        source_file=policy.source_file,
        effective_date=policy.effective_date.isoformat() if policy.effective_date else None,
        description=policy.description,
        status=policy.status,
        is_active=bool(policy.is_active if policy.is_active is not None else True),
        chunks_count=chunks_count,
        company_id=policy.company_id,
        admin_name=policy.admin_name,
        file_path=policy.file_path,
    ).model_dump(mode="json")


@router.get(
    "/{policy_id}/document",
    summary="Get Full Policy Document Content",
    description="Returns the full compiled text and section hierarchy of the policy document for viewing.",
)
def get_policy_document_content(
    policy_id: uuid.UUID,
    viewer: User = Depends(require_pdf_viewer),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    policy = _get_authorized_policy(db, policy_id, viewer)
    _require_policy_owner(policy, viewer, db)

    chunks = (
        db.query(PolicyChunk)
        .filter(PolicyChunk.policy_id == policy_id)
        .order_by(PolicyChunk.chunk_index.asc())
        .all()
    )

    sections = [
        {
            "heading": c.section_heading or f"Section {c.chunk_index + 1}",
            "page": c.page_number,
            "text": c.content,
        }
        for c in chunks
    ]

    full_text = "\n\n".join([f"### {s['heading']} (Page {s['page']})\n{s['text']}" for s in sections])

    return {
        "id": str(policy.id),
        "title": policy.title,
        "version": policy.version,
        "source_file": policy.source_file,
        "effective_date": policy.effective_date.isoformat() if policy.effective_date else None,
        "description": policy.description,
        "status": policy.status,
        "company_id": str(policy.company_id) if policy.company_id else None,
        "sections": sections,
        "full_text": full_text,
    }


@router.get(
    "/{policy_id}/chunks",
    summary="Get Chunks for Policy",
    description="Returns all extracted and vectorized policy chunks for inspection by admin/reviewers.",
)
def get_policy_chunks(
    policy_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    policy = _get_authorized_policy(db, policy_id, current_user)
    _require_policy_owner(policy, current_user, db)
    chunks = (
        db.query(PolicyChunk)
        .filter(PolicyChunk.policy_id == policy_id)
        .order_by(PolicyChunk.chunk_index.asc())
        .all()
    )
    return [
        {
            "id": str(c.id),
            "chunk_index": c.chunk_index,
            "page_number": c.page_number,
            "section_heading": c.section_heading,
            "content": c.content,
            "embedding_id": c.embedding_id,
            "metadata_json": c.metadata_json,
        }
        for c in chunks
    ]


@router.post(
    "/upload",
    summary="Upload and ingest one or more policy documents",
    description="Uploads and processes one or multiple operational policy PDFs for RAG chunking and vector storage.",
)
def upload_policy(
    title: Optional[str] = Form(None),
    titles_json: Optional[str] = Form(None),
    version: str = Form("1.0"),
    effective_date: Optional[date] = Form(None),
    description: Optional[str] = Form(None),
    file: Optional[UploadFile] = File(None),
    files: Optional[List[UploadFile]] = File(None),
    current_user=Depends(require_admin),
    _rate_limit=Depends(limit_upload_requests),
    db: Session = Depends(get_db),
):
    import json
    from pathlib import Path
    import re

    incoming_files: List[UploadFile] = []
    if file is not None:
        incoming_files.append(file)
    if files:
        incoming_files.extend([f for f in files if f is not None])

    if not incoming_files:
        raise HTTPException(status_code=400, detail="Please attach at least one PDF policy file.")

    parsed_titles: List[str] = []
    if titles_json:
        try:
            raw_titles = json.loads(titles_json)
            if isinstance(raw_titles, list):
                parsed_titles = [str(t or "").strip() for t in raw_titles]
        except Exception:
            parsed_titles = []

    def _resolve_title(upload_item: UploadFile, idx: int, multi: bool) -> str:
        if idx < len(parsed_titles) and parsed_titles[idx]:
            return parsed_titles[idx]
        if not multi and title and title.strip():
            return title.strip()
        stem = Path(upload_item.filename or "Policy Document").stem
        cleaned = re.sub(r"[_-]+", " ", stem).strip()
        return cleaned or (title.strip() if title and title.strip() else "Policy Document")

    if len(incoming_files) == 1:
        single_file = incoming_files[0]
        resolved_title = _resolve_title(single_file, 0, multi=False)
        try:
            return PolicyIngestionService.ingest(
                db=db,
                company_id=SiteService._resolve_user_company_id(db, current_user),
                current_user=current_user,
                upload=single_file,
                title=resolved_title,
                version=version,
                effective_date=effective_date,
                description=description,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except Exception as exc:
            import logging
            logging.getLogger("app.policies").exception("Policy ingestion failed")
            raise HTTPException(
                status_code=500,
                detail=f"Policy ingestion failed: {exc}",
            )

    uploaded_results: List[Dict[str, Any]] = []
    failed_results: List[Dict[str, str]] = []
    for idx, upload_item in enumerate(incoming_files):
        item_title = _resolve_title(upload_item, idx, multi=True)
        fname = Path(upload_item.filename or f"policy_{idx + 1}.pdf").name
        try:
            res = PolicyIngestionService.ingest(
                db=db,
                company_id=SiteService._resolve_user_company_id(db, current_user),
                current_user=current_user,
                upload=upload_item,
                title=item_title,
                version=version,
                effective_date=effective_date,
                description=description,
            )
            uploaded_results.append(res)
        except ValueError as exc:
            failed_results.append({"filename": fname, "error": str(exc)})
        except Exception:
            failed_results.append({"filename": fname, "error": "Policy ingestion failed."})

    if not uploaded_results and failed_results:
        first_err = failed_results[0]["error"]
        raise HTTPException(status_code=400, detail=f"All policy uploads failed. First error: {first_err}")

    return {
        "uploaded": uploaded_results,
        "failed": failed_results,
        "total_uploaded": len(uploaded_results),
        "total_failed": len(failed_results),
        "message": (
            f"Uploaded {len(uploaded_results)} policy document(s) successfully."
            if not failed_results
            else f"Uploaded {len(uploaded_results)} policy document(s); {len(failed_results)} failed."
        ),
    }


@router.get(
    "/{policy_id}/file",
    response_class=FileResponse,
    summary="Download or stream policy document PDF",
    description="Streams the uploaded policy PDF file for in-browser PDF viewing. Restricted to Supervisors and Administrators.",
)
def get_policy_file(
    policy_id: uuid.UUID,
    current_user: User = Depends(get_download_user),
    db: Session = Depends(get_db),
) -> FileResponse:
    policy = _get_authorized_policy(db, policy_id, current_user)
    # Same owner/company authorization as the detail endpoint, for ALL callers.
    _require_policy_owner(policy, current_user, db)
    if not policy.file_path:
        raise HTTPException(status_code=404, detail="Policy file not found.")
    storage_root = Path(get_settings().MEDIA_STORAGE_PATH).resolve()
    full_path = (storage_root / policy.file_path).resolve()
    if not full_path.is_relative_to(storage_root):
        raise HTTPException(status_code=404, detail="Policy file not found.")
    if not full_path.is_file():
        raise HTTPException(status_code=404, detail="Physical document file missing on disk.")

    return FileResponse(
        path=full_path,
        filename=Path(policy.source_file or "policy.pdf").name,
        media_type="application/pdf",
        content_disposition_type="inline",
    )


@router.delete(
    "/{policy_id}",
    summary="Deactivate a Policy Document",
    description="Soft-deletes a policy document by marking is_active=false so it is excluded from active policy listings and AI retrieval while preserving database records. Restricted to Administrators.",
)
def delete_policy(
    policy_id: uuid.UUID,
    admin_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    policy = _get_authorized_policy(db, policy_id, admin_user)
    _require_policy_owner(policy, admin_user, db)

    policy_title = policy.title
    policy_src = policy.source_file

    # 1. Soft-delete policy row by marking is_active=False (keep status, chunks, and history intact)
    policy.is_active = False
    db.commit()

    # 2. Clear in-memory BM25 index and cached responses so deactivated policies are no longer used
    try:
        from agentic.tools.search_policies import clear_retrieval_and_cache

        clear_retrieval_and_cache()
    except Exception:
        pass

    return {
        "success": True,
        "is_active": False,
        "message": f"Policy '{policy_title}' was deactivated and excluded from active policies and AI retrieval.",
        "deleted_id": str(policy_id),
    }
