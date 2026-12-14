from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session

from app.api.deps import (
    RoleChecker,
    get_current_user,
    get_db,
    get_download_user,
    limit_upload_requests,
    require_admin,
    require_policy_uploader,
    verify_site_access,
)
from app.config.settings import get_settings
from app.models.knowledge_compliance import Policy, PolicyChunk, Rule
from app.models.users_sites import Site, SiteMembership, User
from app.services.document_ingestion_service import DocumentIngestionService
from app.services.policy_ingestion_service import PolicyIngestionService
from app.services.site_service import SiteService
from app.services.storage_service import storage_service

router = APIRouter()
require_pdf_viewer = RoleChecker(["admin", "super_admin", "supervisor"])


def _scope_policy_query(db: Session, query, current_user: User):
    """Restrict Policy rows to the caller's company and permitted sites."""
    role_low = (current_user.role or "").strip().lower()
    if role_low == "super_admin":
        return query

    company_id = SiteService._resolve_user_company_id(db, current_user)
    if company_id is not None:
        company_site_ids = [
            row[0]
            for row in db.query(Site.id).filter(Site.company_id == company_id).all()
        ]
        company_clauses = [
            Policy.company_id == company_id,
            and_(Policy.company_id.is_(None), Policy.site_id.is_(None)),
        ]
        if company_site_ids:
            company_clauses.append(
                and_(Policy.company_id.is_(None), Policy.site_id.in_(company_site_ids))
            )
        query = query.filter(or_(*company_clauses))

    if role_low not in ("admin", "manager", "supervisor"):
        member_site_ids = [
            row[0]
            for row in db.query(SiteMembership.site_id)
            .filter(SiteMembership.user_id == current_user.id)
            .all()
        ]
        if member_site_ids:
            query = query.filter(
                or_(Policy.site_id.is_(None), Policy.site_id.in_(member_site_ids))
            )
        else:
            query = query.filter(Policy.site_id.is_(None))

    return query


def _get_authorized_policy(db: Session, policy_id: uuid.UUID, current_user: User) -> Policy:
    """Fetch a policy by ID and enforce tenant company & site clearance."""
    policy = db.query(Policy).filter(Policy.id == policy_id).first()
    if not policy:
        raise HTTPException(status_code=404, detail="Policy document not found.")

    role_low = (current_user.role or "").strip().lower()
    if role_low == "super_admin":
        return policy

    caller_company_id = SiteService._resolve_user_company_id(db, current_user)
    policy_company_id = policy.company_id
    if policy_company_id is None and policy.site_id is not None:
        policy_company_id = db.query(Site.company_id).filter(Site.id == policy.site_id).scalar()

    if caller_company_id is not None and policy_company_id is not None and policy_company_id != caller_company_id:
        raise HTTPException(
            status_code=403,
            detail="Access denied: policy belongs to another company.",
        )

    if policy.site_id is not None:
        verify_site_access(policy.site_id, current_user, db)

    return policy


class PolicySummaryResponse(BaseModel):
    id: uuid.UUID
    title: str
    version: str
    source_file: str
    effective_date: Optional[str] = None
    description: Optional[str] = None
    status: str
    chunks_count: int = 0
    company_id: Optional[uuid.UUID] = None
    site_id: Optional[uuid.UUID] = None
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


def _require_policy_owner(policy: Policy, current_user: User) -> None:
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
    user_company_id = getattr(current_user, "company_id", None)
    if user_company_id is not None and policy.company_id is not None and policy.company_id != user_company_id:
        raise HTTPException(
            status_code=403,
            detail="Only the administrator who uploaded this policy document can access it.",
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
            chunks_count=int(chunks_count or 0),
            company_id=p.company_id,
            site_id=p.site_id,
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
    _viewer: User = Depends(require_pdf_viewer),
    db: Session = Depends(get_db),
) -> FileResponse:
    from pathlib import Path
    from sqlalchemy import text

    cutoff = datetime.now(timezone.utc) - timedelta(days=30)
    row = db.execute(
        text(
            """
            SELECT doc_id, title, source_file, file_path
            FROM document
            WHERE doc_id = :doc_id
              AND created_at >= :cutoff
            """
        ),
        {"doc_id": doc_id, "cutoff": cutoff},
    ).mappings().first()

    if not row or not row.get("file_path"):
        raise HTTPException(status_code=404, detail="Uploaded document file not found or expired.")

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
    _viewer: User = Depends(require_pdf_viewer),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    from sqlalchemy import text

    cutoff = datetime.now(timezone.utc) - timedelta(days=30)
    doc = db.execute(
        text(
            """
            SELECT doc_id, title, source_file, description, created_at
            FROM document
            WHERE doc_id = :doc_id
              AND created_at >= :cutoff
            """
        ),
        {"doc_id": doc_id, "cutoff": cutoff},
    ).mappings().first()
    if not doc:
        raise HTTPException(status_code=404, detail="Uploaded document not found or expired.")

    chunks = db.execute(
        text(
            """
            SELECT doc_index, page_number, section_heading, content
            FROM document_chunks
            WHERE doc_id = :doc_id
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
    description="Permanently deletes an uploaded document, purging all associated chunks, media record, and disk/MinIO files. Restricted to Administrators.",
)
def delete_uploaded_document(
    doc_id: str,
    admin_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    res = DocumentIngestionService.delete_document_everywhere(db=db, doc_id=doc_id)
    if not res.get("found"):
        raise HTTPException(status_code=404, detail="Uploaded document not found.")
    try:
        from app.services.audit_service import AuditService

        parsed_doc_uuid = uuid.UUID(str(doc_id)) if len(str(doc_id)) == 36 else None
        AuditService.record_event(
            db,
            action="delete_document",
            entity_type="document",
            entity_id=parsed_doc_uuid,
            user_id=admin_user.id,
            details={"doc_id": str(doc_id), "result": res},
            commit=True,
        )
    except Exception:
        pass
    return {
        "success": True,
        "message": "Uploaded document, chunks, and stored files were permanently deleted.",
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
    _require_policy_owner(policy, current_user)

    chunks_count = db.query(func.count(PolicyChunk.id)).filter(PolicyChunk.policy_id == policy_id).scalar() or 0

    return PolicySummaryResponse(
        id=policy.id,
        title=policy.title,
        version=policy.version,
        source_file=policy.source_file,
        effective_date=policy.effective_date.isoformat() if policy.effective_date else None,
        description=policy.description,
        status=policy.status,
        chunks_count=chunks_count,
        company_id=policy.company_id,
        site_id=policy.site_id,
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
    _require_policy_owner(policy, viewer)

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
        "site_id": str(policy.site_id) if policy.site_id else None,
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
    _require_policy_owner(policy, current_user)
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
    site_id: Optional[uuid.UUID] = Form(None),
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
                site_id=site_id,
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
                site_id=site_id,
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
    if not policy.file_path:
        raise HTTPException(status_code=404, detail="Policy file not found.")

    if policy.admin_name is not None and _is_admin_user(current_user):
        _require_policy_owner(policy, current_user)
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
    summary="Delete a Policy Document",
    description="Permanently deletes a policy document, purging all associated vector chunks and storage/MinIO files. Restricted to Administrators.",
)
def delete_policy(
    policy_id: uuid.UUID,
    admin_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    policy = _get_authorized_policy(db, policy_id, admin_user)
    _require_policy_owner(policy, admin_user)

    rel_path = policy.file_path
    policy_title = policy.title
    policy_src = policy.source_file

    # 1. Detach any rules referencing this policy and purge all chunks + policy row
    db.query(Rule).filter(Rule.policy_id == policy_id).update({"policy_id": None}, synchronize_session=False)
    db.query(PolicyChunk).filter(PolicyChunk.policy_id == policy_id).delete(synchronize_session=False)
    db.delete(policy)
    from app.services.audit_service import AuditService

    AuditService.record_event(
        db,
        action="delete_policy",
        entity_type="policy",
        entity_id=policy_id,
        user_id=admin_user.id,
        details={"title": policy_title, "source_file": policy_src},
    )
    db.commit()

    # 2. Clean up disk and MinIO storage
    if rel_path:
        try:
            storage_service.delete_file(rel_path)
        except Exception:
            pass

    # 3. Clear in-memory BM25 index and cached responses
    try:
        from agentic.tools.search_policies import clear_retrieval_and_cache

        clear_retrieval_and_cache()
    except Exception:
        pass

    return {
        "success": True,
        "message": f"Policy '{policy_title}' and all associated vector chunks were deleted from everywhere.",
        "deleted_id": str(policy_id),
    }
