import contextvars
import json
import queue
import threading
from typing import Optional
import uuid
from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy.orm import Session
from app.api.deps import (
    get_current_user,
    get_db,
    limit_agent_requests,
    limit_upload_requests,
)
from app.core.exceptions import NotFoundError
from app.core.tracing import defer_trace_finish, finish_active_trace, get_current_trace_id
from app.db.session import SessionLocal
from app.models.users_sites import User
from app.schemas.chat import (
    AgentRunAuditResponse,
    ChatAttachmentUploadResponse,
    ChatMessageCreate,
    ChatMessageResponse,
    ChatQueryResponse,
    ChatSessionCreate,
    ChatSessionResponse,
    MultimodalVQAResponse,
)
from app.schemas.common import PaginatedResponse
from app.services.chat_service import ChatService
from app.services.storage_service import storage_service

router = APIRouter()


@router.get(
    "/sessions",
    response_model=PaginatedResponse[ChatSessionResponse],
    summary="List User Chat Sessions",
    description="Lists all conversational chat sessions created by the authenticated user.",
)
def list_chat_sessions(
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PaginatedResponse[ChatSessionResponse]:
    """List chat sessions for the current user."""
    items, total = ChatService.list_sessions(db, current_user, limit=limit, offset=offset)
    return PaginatedResponse(items=items, total=total, limit=limit, offset=offset)


@router.post(
    "/sessions",
    response_model=ChatSessionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create Chat Session",
    description="Starts a new conversational session with optional site context.",
)
def create_chat_session(
    payload: ChatSessionCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ChatSessionResponse:
    """Create a new chat conversation thread."""
    return ChatService.create_session(db, current_user, payload)


@router.get(
    "/sessions/{session_id}",
    response_model=ChatSessionResponse,
    summary="Get Chat Session Metadata",
    description="Retrieves session title, site context, and timestamps.",
)
def get_chat_session(
    session_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ChatSessionResponse:
    """Get chat session details."""
    return ChatService.get_session(db, session_id, current_user)


@router.delete(
    "/sessions/{session_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete Chat Session",
    description="Deletes a chat session and its message history.",
)
def delete_chat_session(
    session_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """Delete a chat session owned by the user."""
    ChatService.delete_session(db, session_id, current_user)


@router.get(
    "/sessions/{session_id}/messages",
    response_model=PaginatedResponse[ChatMessageResponse],
    summary="Get Chat Message History",
    description="Retrieves conversational history, citations, and attachments for a session.",
)
def get_chat_messages(
    session_id: uuid.UUID,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PaginatedResponse[ChatMessageResponse]:
    """Retrieve message history for a chat session."""
    items, total = ChatService.get_messages(db, session_id, current_user, limit=limit, offset=offset)
    return PaginatedResponse(items=items, total=total, limit=limit, offset=offset)


@router.post(
    "/sessions/{session_id}/messages",
    response_model=ChatQueryResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Send Multimodal Chat Message",
    description="Sends a user question with optional attached media. Returns grounded assistant answer with policy citations.",
)
def send_chat_message(
    session_id: uuid.UUID,
    payload: ChatMessageCreate,
    current_user: User = Depends(limit_agent_requests),
    db: Session = Depends(get_db),
) -> ChatQueryResponse:
    """Send user message and receive grounded AI assistant response."""
    response = ChatService.send_message(db, session_id, current_user, payload)
    from app.services.audit_service import AuditService
    AuditService.record_event(
        db,
        "agent_run_completed",
        actor=current_user,
        target_type="agent_run",
        target_id=response.audit_run_id,
        details={"session_id": str(session_id), "route": response.route, "trace_id": response.trace_id, "tools_called": [x.get("tool") for x in response.tools_called if isinstance(x, dict)]},
        commit=True,
    )
    return response


@router.post(
    "/sessions/{session_id}/messages/stream",
    summary="Stream Multimodal Chat Message over SSE",
    description=(
        "Streams agent reasoning status, route decisions, intermediate tool-call events (`tool`), "
        "progressive answer tokens (`token`), policy citations (`citations`), and final metadata (`done`) "
        "as Server-Sent Events (`text/event-stream`)."
    ),
)
def stream_chat_message(
    session_id: uuid.UUID,
    payload: ChatMessageCreate,
    current_user: User = Depends(limit_agent_requests),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    """Stream agent execution progress and token-by-token response over SSE."""
    ChatService.get_session(db, session_id, current_user)
    user_id = current_user.id
    defer_trace_finish()
    parent_trace_id = get_current_trace_id()
    parent_ctx = contextvars.copy_context()

    def _sse_generator():
        ev_queue: "queue.Queue[Optional[dict]]" = queue.Queue()
        done_sentinel = {"__sentinel__": True}

        def _worker():
            worker_db = SessionLocal()
            worker_status = 200
            worker_error: Optional[str] = None
            try:
                worker_user = worker_db.query(User).filter(User.id == user_id).first()
                if not worker_user:
                    worker_status = 404
                    worker_error = "Authenticated user not found."
                    ev_queue.put({"type": "error", "error": worker_error})
                    return
                response = ChatService.send_message(
                    db=worker_db,
                    session_id=session_id,
                    user=worker_user,
                    payload=payload,
                    event_callback=ev_queue.put,
                )
                from app.services.audit_service import AuditService
                AuditService.record_event(
                    worker_db,
                    "agent_run_completed",
                    actor=worker_user,
                    target_type="agent_run",
                    target_id=response.audit_run_id,
                    details={"session_id": str(session_id), "route": response.route, "trace_id": response.trace_id, "tools_called": [x.get("tool") for x in response.tools_called if isinstance(x, dict)]},
                    commit=True,
                )
                ev_queue.put({"type": "citations", "citations": response.citations or []})
                final_trace = finish_active_trace(status_code=200)
                trace_id_out = (final_trace or {}).get("trace_id") or response.trace_id or parent_trace_id
                trace_spans_out = (final_trace or {}).get("spans") or response.trace_spans or []
                ev_queue.put({
                    "type": "done",
                    "session_id": str(response.session_id),
                    "assistant_message": response.assistant_message.model_dump(mode="json"),
                    "route": response.route,
                    "citations": response.citations or [],
                    "audit_run_id": str(response.audit_run_id) if response.audit_run_id else None,
                    "total_tokens": response.total_tokens,
                    "estimated_cost_usd": response.estimated_cost_usd,
                    "latency_ms": response.latency_ms,
                    "tools_called": response.tools_called or [],
                    "trace_id": trace_id_out,
                    "trace_spans": trace_spans_out,
                })
            except Exception as exc:
                worker_status = 500
                worker_error = str(exc)
                finish_active_trace(status_code=worker_status, error=worker_error)
                ev_queue.put({"type": "error", "error": worker_error})
            finally:
                try:
                    worker_db.close()
                except Exception:
                    pass
                ev_queue.put(done_sentinel)

        worker_thread = threading.Thread(target=parent_ctx.run, args=(_worker,), daemon=True)
        worker_thread.start()

        while True:
            item = ev_queue.get()
            if item is done_sentinel:
                break
            evt_type = str(item.get("type") or "message")
            payload_json = json.dumps(item, default=str)
            yield f"event: {evt_type}\ndata: {payload_json}\n\n"

    return StreamingResponse(
        _sse_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post(
    "/upload-attachment",
    response_model=ChatAttachmentUploadResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload Multimodal Chat Attachment",
    description="Uploads photo, video, PDF, or Excel spreadsheet to MinIO and records a Media row for Intelligence Chat.",
)
def upload_chat_attachment(
    file: UploadFile = File(..., description="Binary media file (photo, video, PDF, Excel sheet)"),
    session_id: Optional[uuid.UUID] = Form(None, description="Optional chat session ID"),
    current_user: User = Depends(limit_upload_requests),
    db: Session = Depends(get_db),
) -> ChatAttachmentUploadResponse:
    """Stream chat attachment to disk/MinIO and immediately persist a Media row."""
    from app.models.inspections_media import Media

    chat_session = None
    if session_id is not None:
        chat_session = ChatService.require_attachment_session(db, session_id, current_user)
    res = storage_service.save_chat_attachment(
        file=file,
        session_id=session_id,
        owner_id=current_user.id,
    )
    inline_preview_b64 = None
    try:
        saved_abs = storage_service.resolve_chat_attachment_path(res["path"])
        inline_preview_b64 = storage_service.build_inline_preview_b64(
            saved_abs, res.get("media_type")
        )
    except Exception:
        inline_preview_b64 = None
    media_meta = {
        "source": "chat_messages",
        "friendly_type": res["type"],
        "sha256": res.get("sha256"),
        "storage_backend": res.get("storage_backend") or "local",
        "minio_bucket": res.get("minio_bucket") or storage_service.minio_bucket,
        "minio_object_key": res.get("minio_key"),
        "original_filename": res["filename"],
        "chat_session_id": str(session_id) if session_id else None,
        "attachment_id": str(res["id"]),
    }
    if inline_preview_b64:
        media_meta["inline_preview_jpeg_b64"] = inline_preview_b64
    media_rec = Media(
        id=res["id"],
        inspection_id=None,
        chat_message_id=None,
        site_id=chat_session.site_id if chat_session is not None else None,
        uploaded_by=current_user.id,
        source="chat_messages",
        type=res.get("media_type") or "doc",
        path=res["path"],
        filename=res["filename"],
        mime_type=res["mime_type"],
        file_size_bytes=res["file_size_bytes"],
        metadata_json=media_meta,
        is_annotated=False,
    )
    db.add(media_rec)
    db.commit()
    return ChatAttachmentUploadResponse(
        id=str(res["id"]),
        name=res["filename"],
        type=res["type"],
        mime_type=res["mime_type"],
        size=res["file_size_bytes"],
        path=res["path"],
        download_url=f"/api/v1/chat/attachments/{res['id']}",
    )


@router.get(
    "/attachments/{attachment_id}",
    summary="Download or Stream Chat Attachment",
    description="Streams uploaded chat media (photo, video, PDF, Excel) from secure storage or MinIO.",
)
def download_chat_attachment(
    attachment_id: uuid.UUID,
    path: Optional[str] = Query(
        None,
        description="Deprecated and ignored; retained only for legacy URL compatibility.",
        include_in_schema=False,
    ),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FileResponse:
    """Stream a chat attachment after verifying persisted ownership."""
    from app.core.exceptions import ForbiddenError

    try:
        record, safe_path = ChatService.resolve_authorized_attachment(
            db, current_user, attachment_id
        )
    except NotFoundError:
        raise NotFoundError(message="Chat attachment not found.")

    mime_type = record.get("mime_type")
    if not mime_type:
        _, mime_type = storage_service.validate_file_metadata(safe_path.name)
    is_pdf = safe_path.name.lower().endswith(".pdf") or mime_type == "application/pdf"
    if is_pdf and (current_user.role or "").lower() not in ("admin", "super_admin", "supervisor"):
        raise ForbiddenError(
            message="Only Supervisors and Administrators can open cited PDF documents.",
            detail={"user_role": current_user.role, "attachment_id": str(attachment_id)},
        )
    if is_pdf:
        return FileResponse(
            path=str(safe_path),
            media_type="application/pdf",
            filename=safe_path.name,
            content_disposition_type="inline",
        )
    return FileResponse(path=str(safe_path), media_type=mime_type, filename=safe_path.name)


@router.post(
    "/vqa",
    response_model=MultimodalVQAResponse,
    summary="Multimodal Visual Question Answering (Image + Question)",
    description=(
        "Accepts an uploaded photo together with a question, passes both to a vision-capable model "
        "(with local CV detection fallback), and combines visual understanding with retrieved policy clauses."
    ),
)
async def answer_visual_question(
    image: UploadFile = File(..., description="Photo to inspect and reason about"),
    question: str = Form(..., min_length=2, description="Question about the image (e.g. 'Is this acceptable under our policy?')"),
    include_policy: bool = Form(True, description="Whether to retrieve and cite policy clauses when answering"),
    _current_user: User = Depends(limit_agent_requests),
    db: Session = Depends(get_db),
) -> MultimodalVQAResponse:
    """Direct multimodal visual Q&A endpoint combining photo inspection and policy retrieval."""
    from pathlib import Path
    import sys
    import tempfile
    from app.services.detection_service import DetectionService

    raw_bytes = await image.read()
    root_dir = str(Path(__file__).resolve().parents[4])
    if root_dir not in sys.path:
        sys.path.insert(0, root_dir)

    detections = []
    obstacle_classification = None
    try:
        ext = Path(image.filename or "photo.jpg").suffix or ".jpg"
        with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tmp:
            tmp.write(raw_bytes)
            tmp_path = tmp.name
        detections, _, obstacle_classification = DetectionService.run_parallel_detection_and_classification(tmp_path)
        Path(tmp_path).unlink(missing_ok=True)
    except Exception:
        detections = []
        obstacle_classification = None

    from genai.qa.multimodal_vqa import MultimodalVQA

    tool_ctx = ChatService._build_tool_context(db, _current_user, None)
    vqa = MultimodalVQA()
    res = vqa.answer_image_question(
        question=question,
        image_bytes=raw_bytes,
        include_policy=include_policy,
        visual_detections=detections,
        obstacle_classification=obstacle_classification,
        tool_context=tool_ctx,
    )
    res["trace_id"] = get_current_trace_id()
    return MultimodalVQAResponse(**res)


@router.get(
    "/agent-runs",
    response_model=PaginatedResponse[AgentRunAuditResponse],
    summary="List Agent Audit Trail Runs",
    description=(
        "Lists recorded agent runs including question, route, ordered tool calls (arguments & results), "
        "tokens, cost, latency, and reconstructed output."
    ),
)
def list_agent_runs(
    session_id: Optional[uuid.UUID] = Query(None, description="Optional chat session filter"),
    route: Optional[str] = Query(None, description="Optional route filter"),
    status_filter: Optional[str] = Query(None, alias="status", description="Optional status filter"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PaginatedResponse[AgentRunAuditResponse]:
    """Retrieve agent audit trail runs."""
    items, total = ChatService.list_agent_runs(
        db=db,
        current_user=current_user,
        session_id=session_id,
        route=route,
        status=status_filter,
        limit=limit,
        offset=offset,
    )
    return PaginatedResponse(items=items, total=total, limit=limit, offset=offset)


@router.get(
    "/agent-runs/{run_id}",
    response_model=AgentRunAuditResponse,
    summary="Get Single Agent Audit Run for Full Reconstruction",
    description="Reconstructs a complete past agent answer from the audit record alone (question, route, tool calls, tokens, cost, latency, and output).",
)
def get_agent_run(
    run_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AgentRunAuditResponse:
    """Inspect a single agent run audit record."""
    return ChatService.get_agent_run(db=db, run_id=run_id, current_user=current_user)
