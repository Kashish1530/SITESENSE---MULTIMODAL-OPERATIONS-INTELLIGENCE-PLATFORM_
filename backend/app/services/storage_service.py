import hashlib
import logging
import os
from pathlib import Path
import re
import socket
import time
from typing import Any, Callable, Dict, Optional, Tuple, TypeVar
import uuid
from fastapi import UploadFile
from PIL import Image
from app.config.settings import get_settings
from app.core.exceptions import BadRequestError, InternalServerError

logger = logging.getLogger("app.storage")
settings = get_settings()

T = TypeVar("T")

# Allowed extensions and classification
ALLOWED_EXTENSIONS: Dict[str, str] = {
    # Images & scanned images
    ".jpg": "image",
    ".jpeg": "image",
    ".png": "image",
    ".webp": "image",
    ".bmp": "image",
    ".tiff": "image",
    # Videos
    ".mp4": "video",
    ".mov": "video",
    ".avi": "video",
    ".mkv": "video",
    ".webm": "video",
    # Documents & Spreadsheets
    ".pdf": "doc",
    ".docx": "doc",
    ".doc": "doc",
    ".xlsx": "doc",
    ".xls": "doc",
    ".csv": "doc",
    ".json": "doc",
    ".txt": "doc",
    ".md": "doc",
}

# Default MIME type mapping fallback
MIME_TYPE_MAPPING: Dict[str, str] = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
    ".tiff": "image/tiff",
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
    ".avi": "video/x-msvideo",
    ".mkv": "video/x-matroska",
    ".webm": "video/webm",
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".doc": "application/msword",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".xls": "application/vnd.ms-excel",
    ".csv": "text/csv",
    ".json": "application/json",
    ".txt": "text/plain",
    ".md": "text/markdown",
}


class StorageService:
    """Manages file storage, path isolation, integrity, and media metadata extraction with MinIO and local fallback."""

    def __init__(self, base_dir: Optional[str] = None):
        self.base_dir = Path(base_dir or settings.MEDIA_STORAGE_PATH).resolve()
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.max_size_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
        self.minio_bucket = settings.MINIO_BUCKET_NAME
        self._last_minio_attempt_ts: float = 0.0
        self._minio_retry_cooldown_s: float = 30.0

        # MinIO S3 Object Storage Client (lazy-reconnectable so startup ordering never disables MinIO permanently)
        self.minio_client = None
        self._get_minio_client(force=True)

    def _get_minio_client(self, force: bool = False):
        """Return an active MinIO client, lazily connecting/reconnecting when STORAGE_BACKEND='minio'."""
        if getattr(settings, "STORAGE_BACKEND", "local").lower() != "minio":
            return None

        if self.minio_client is not None and not force:
            return self.minio_client

        now = time.monotonic()
        if not force and (now - self._last_minio_attempt_ts) < self._minio_retry_cooldown_s:
            return None

        self._last_minio_attempt_ts = now
        try:
            endpoint_clean = re.sub(r"^https?://", "", str(settings.MINIO_ENDPOINT or "localhost:9000")).split("/")[0]
            if ":" in endpoint_clean:
                host, port_str = endpoint_clean.rsplit(":", 1)
                port = int(port_str)
            else:
                host = endpoint_clean
                port = 443 if settings.MINIO_SECURE else 9000
            with socket.create_connection((host, port), timeout=0.3):
                pass

            from minio import Minio

            client = Minio(
                endpoint=settings.MINIO_ENDPOINT,
                access_key=settings.MINIO_ACCESS_KEY,
                secret_key=settings.MINIO_SECRET_KEY,
                secure=settings.MINIO_SECURE,
            )
            if not client.bucket_exists(self.minio_bucket):
                client.make_bucket(self.minio_bucket)
            self.minio_client = client
            logger.info(
                f"Connected to MinIO at {settings.MINIO_ENDPOINT}, bucket: '{self.minio_bucket}'"
            )
            return self.minio_client
        except OSError:
            logger.info(
                f"MinIO not running at {settings.MINIO_ENDPOINT}; using local storage fallback."
            )
            self.minio_client = None
            return None
        except Exception as e:
            logger.warning(
                f"Could not connect to MinIO ({e}). Falling back to local storage for now; will retry."
            )
            self.minio_client = None
            return None

    def _run_minio_op(self, op: Callable[[Any], T]) -> T:
        """Execute a MinIO client operation, reconnecting once if a stale client fails."""
        client = self._get_minio_client()
        if client is None:
            raise ConnectionError("MinIO client is unavailable.")
        try:
            return op(client)
        except Exception:
            self.minio_client = None
            client = self._get_minio_client(force=True)
            if client is None:
                raise
            return op(client)

    def sanitize_filename(self, filename: str) -> str:
        """Sanitize filename to prevent directory traversal or filesystem corruption."""
        name = os.path.basename(filename)
        # Strip path traversal attempts and special characters
        name = re.sub(r"[^\w\.-]", "_", name)
        return name or "file"

    @staticmethod
    def _to_minio_key(relative_path: str) -> str:
        """Map a relative storage path to its MinIO object key, preserving chat/, policies/, and inspections/ prefixes."""
        clean_key = relative_path.replace("\\", "/").lstrip("/")
        if clean_key.startswith(("inspections/", "chat/", "policies/")):
            return clean_key
        return f"inspections/{clean_key}"

    def get_extension(self, filename: str) -> str:
        """Extract lowercase file extension."""
        _, ext = os.path.splitext(filename)
        return ext.lower()

    def validate_file_metadata(self, filename: str, content_type: Optional[str] = None) -> Tuple[str, str]:
        """Validate filename extension and determine media type (image | video | doc)."""
        ext = self.get_extension(filename)
        if not ext or ext not in ALLOWED_EXTENSIONS:
            allowed = ", ".join(sorted(ALLOWED_EXTENSIONS.keys()))
            raise BadRequestError(
                message=f"Unsupported file format '{ext}'. Allowed extensions: {allowed}",
                detail={"filename": filename, "extension": ext, "allowed": allowed},
            )

        media_type = ALLOWED_EXTENSIONS[ext]
        mime_type = content_type or MIME_TYPE_MAPPING.get(ext, "application/octet-stream")
        return media_type, mime_type

    def resolve_safe_path(self, relative_path: str) -> Path:
        """Resolve a relative storage path safely, ensuring it resides inside base_dir."""
        # Normalize separators
        clean_relative = relative_path.replace("\\", "/").lstrip("/")
        target = (self.base_dir / clean_relative).resolve()
        try:
            target.relative_to(self.base_dir)
        except ValueError:
            raise BadRequestError(
                message="Invalid storage path: directory traversal detected.",
                detail={"path": relative_path},
            )
        return target

    def save_file_stream(
        self,
        file: UploadFile,
        inspection_id: uuid.UUID,
    ) -> Dict[str, Any]:
        """Stream an uploaded file to disk with size checks, hashing, and metadata extraction."""
        original_name = file.filename or "upload"
        sanitized = self.sanitize_filename(original_name)
        media_type, mime_type = self.validate_file_metadata(sanitized, file.content_type)

        # Create inspection-specific subfolder
        subfolder = self.base_dir / str(inspection_id)
        subfolder.mkdir(parents=True, exist_ok=True)

        unique_prefix = uuid.uuid4().hex[:12]
        unique_filename = f"{unique_prefix}_{sanitized}"
        target_path = subfolder / unique_filename
        relative_path = f"{inspection_id}/{unique_filename}"

        hasher = hashlib.sha256()
        total_size = 0
        chunk_size = 1024 * 1024  # 1MB buffer

        try:
            file.file.seek(0)
            with open(target_path, "wb") as f_out:
                while True:
                    chunk = file.file.read(chunk_size)
                    if not chunk:
                        break
                    total_size += len(chunk)
                    if total_size > self.max_size_bytes:
                        raise BadRequestError(
                            message=f"File exceeds maximum allowed size of {settings.MAX_UPLOAD_SIZE_MB}MB.",
                            detail={
                                "max_size_mb": settings.MAX_UPLOAD_SIZE_MB,
                                "bytes_received": total_size,
                            },
                        )
                    hasher.update(chunk)
                    f_out.write(chunk)
        except Exception as e:
            # Clean up partial file on failure
            if target_path.exists():
                try:
                    target_path.unlink()
                except OSError:
                    pass
            if isinstance(e, BadRequestError):
                raise
            raise InternalServerError(
                message="Failed to write uploaded file to storage.",
                detail={"error": str(e)},
            )

        metadata: Dict[str, Any] = {
            "sha256": hasher.hexdigest(),
            "original_filename": original_name,
        }

        # Extract image dimensions if image
        if media_type == "image":
            try:
                with Image.open(target_path) as img:
                    metadata["width"] = img.width
                    metadata["height"] = img.height
                    metadata["format"] = img.format
                    metadata["color_mode"] = img.mode
            except Exception:
                # If Pillow cannot parse metadata, continue without crashing
                pass

        # Stream binary object into MinIO
        minio_object_key = f"inspections/{inspection_id}/{unique_filename}"
        if getattr(settings, "STORAGE_BACKEND", "local").lower() == "minio":
            try:
                def _put(client: Any) -> None:
                    with open(target_path, "rb") as f_data:
                        client.put_object(
                            bucket_name=self.minio_bucket,
                            object_name=minio_object_key,
                            data=f_data,
                            length=total_size,
                            content_type=mime_type,
                        )

                self._run_minio_op(_put)
                metadata["storage_backend"] = "minio"
                metadata["minio_bucket"] = self.minio_bucket
                metadata["minio_object_key"] = minio_object_key
            except Exception as e:
                logger.warning(f"Failed to stream to MinIO: {e}")
                metadata["storage_backend"] = "local"
        else:
            metadata["storage_backend"] = "local"

        return {
            "relative_path": relative_path,
            "filename": original_name,
            "media_type": media_type,
            "mime_type": mime_type,
            "file_size_bytes": total_size,
            "metadata": metadata,
        }

    def delete_file(self, relative_path: str) -> bool:
        """Safely delete a file from disk and MinIO if it exists."""
        deleted = False
        try:
            target = self.resolve_safe_path(relative_path)
            if target.exists() and target.is_file():
                target.unlink()
                deleted = True
        except Exception:
            pass

        if getattr(settings, "STORAGE_BACKEND", "local").lower() == "minio":
            try:
                object_key = self._to_minio_key(relative_path)
                self._run_minio_op(lambda client: client.remove_object(self.minio_bucket, object_key))
                deleted = True
            except Exception:
                pass

        return deleted

    def file_exists(self, relative_path: str) -> bool:
        """Check if file exists on disk or in MinIO."""
        try:
            target = self.resolve_safe_path(relative_path)
            if target.exists() and target.is_file():
                return True
        except Exception:
            pass

        if getattr(settings, "STORAGE_BACKEND", "local").lower() == "minio":
            try:
                object_key = self._to_minio_key(relative_path)
                self._run_minio_op(lambda client: client.stat_object(self.minio_bucket, object_key))
                return True
            except Exception:
                pass

        return False

    def get_absolute_path(self, relative_path: str) -> Path:
        """Get absolute Path object for streaming with automatic MinIO retrieval if missing on disk."""
        target = self.resolve_safe_path(relative_path)
        if not target.exists() or not target.is_file():
            # Check MinIO and retrieve if present
            if getattr(settings, "STORAGE_BACKEND", "local").lower() == "minio":
                try:
                    object_key = self._to_minio_key(relative_path)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    self._run_minio_op(
                        lambda client: client.fget_object(self.minio_bucket, object_key, str(target))
                    )
                    if target.exists() and target.is_file():
                        return target
                except Exception as e:
                    logger.warning(f"Could not retrieve '{relative_path}' from MinIO: {e}")

            raise BadRequestError(
                message="Target media file does not exist on storage.",
                detail={"path": relative_path},
            )
        return target

    def _ensure_minio_bucket(self) -> None:
        """Create MinIO bucket if it does not exist yet."""
        client = self._get_minio_client()
        if client and not client.bucket_exists(self.minio_bucket):
            client.make_bucket(self.minio_bucket)

    def upload_local_file(
        self,
        local_path: Path | str,
        relative_path: str,
        content_type: str = "image/jpeg",
    ) -> Optional[str]:
        """Upload an existing local file (e.g. annotated image or OCR JSON) to MinIO if configured."""
        if getattr(settings, "STORAGE_BACKEND", "local").lower() != "minio":
            return None
        try:
            object_key = self._to_minio_key(relative_path)
            self._run_minio_op(
                lambda client: client.fput_object(
                    bucket_name=self.minio_bucket,
                    object_name=object_key,
                    file_path=str(local_path),
                    content_type=content_type,
                )
            )
            return object_key
        except Exception as e:
            logger.warning(f"Failed to upload '{relative_path}' to MinIO: {e}")
            return None

    def get_presigned_url(self, relative_path: str, expiry_hours: int = 1) -> Optional[str]:
        """Generate direct presigned URL from MinIO."""
        if getattr(settings, "STORAGE_BACKEND", "local").lower() != "minio":
            return None
        try:
            from datetime import timedelta

            object_key = self._to_minio_key(relative_path)
            return self._run_minio_op(
                lambda client: client.presigned_get_object(
                    self.minio_bucket, object_key, expires=timedelta(hours=expiry_hours)
                )
            )
        except Exception as e:
            logger.warning(f"Could not generate presigned URL: {e}")
            return None

    def save_chat_attachment(
        self,
        file: UploadFile,
        session_id: Optional[uuid.UUID] = None,
    ) -> Dict[str, Any]:
        """Stream an uploaded multimodal chat attachment (photo, video, PDF, or Excel) to disk and MinIO."""
        original_name = file.filename or "attachment"
        sanitized = self.sanitize_filename(original_name)
        media_type, mime_type = self.validate_file_metadata(sanitized, file.content_type)

        sess_folder = str(session_id) if session_id else "general"
        subfolder = self.base_dir / "chat" / sess_folder
        subfolder.mkdir(parents=True, exist_ok=True)

        unique_prefix = uuid.uuid4().hex[:12]
        unique_filename = f"{unique_prefix}_{sanitized}"
        target_path = subfolder / unique_filename
        relative_path = f"chat/{sess_folder}/{unique_filename}"

        hasher = hashlib.sha256()
        total_size = 0
        chunk_size = 1024 * 1024

        try:
            file.file.seek(0)
            with open(target_path, "wb") as f_out:
                while True:
                    chunk = file.file.read(chunk_size)
                    if not chunk:
                        break
                    total_size += len(chunk)
                    if total_size > self.max_size_bytes:
                        raise BadRequestError(
                            message=f"File exceeds maximum allowed size of {settings.MAX_UPLOAD_SIZE_MB}MB.",
                            detail={
                                "max_size_mb": settings.MAX_UPLOAD_SIZE_MB,
                                "bytes_received": total_size,
                            },
                        )
                    hasher.update(chunk)
                    f_out.write(chunk)
        except Exception as e:
            if target_path.exists():
                try:
                    target_path.unlink()
                except OSError:
                    pass
            if isinstance(e, BadRequestError):
                raise
            raise InternalServerError(
                message="Failed to write uploaded chat attachment to storage.",
                detail={"error": str(e)},
            )

        minio_key = f"chat/{sess_folder}/{unique_filename}"
        if getattr(settings, "STORAGE_BACKEND", "local").lower() == "minio":
            try:
                self._run_minio_op(
                    lambda client: client.fput_object(
                        bucket_name=self.minio_bucket,
                        object_name=minio_key,
                        file_path=str(target_path),
                        content_type=mime_type,
                    )
                )
            except Exception as exc:
                logger.warning(f"Failed to sync chat attachment '{minio_key}' to MinIO: {exc}")

        ext = self.get_extension(sanitized)
        if ext in [".xlsx", ".xls", ".csv"]:
            friendly_type = "excel"
        elif ext in [".pdf"]:
            friendly_type = "pdf"
        elif ext in [".mp4", ".mov", ".avi", ".mkv", ".webm"]:
            friendly_type = "video"
        elif ext in [".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tiff"]:
            friendly_type = "image"
        else:
            friendly_type = "doc"

        return {
            "id": uuid.uuid4(),
            "filename": original_name,
            "type": friendly_type,
            "media_type": media_type,
            "mime_type": mime_type,
            "file_size_bytes": total_size,
            "path": relative_path,
            "minio_key": minio_key,
            "sha256": hasher.hexdigest(),
        }


# Singleton instance
storage_service = StorageService()
