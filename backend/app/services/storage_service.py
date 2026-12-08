
import hashlib
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
import re
import time
from typing import Any, Callable, Dict, Optional, Tuple, TypeVar
import uuid
import zipfile

from fastapi import UploadFile
from PIL import Image, UnidentifiedImageError

from app.config.settings import get_settings
from app.core.exceptions import BadRequestError, InternalServerError

logger = logging.getLogger("app.storage")
settings = get_settings()

T = TypeVar("T")

ALLOWED_EXTENSIONS: Dict[str, str] = {
    ".jpg": "image",
    ".jpeg": "image",
    ".png": "image",
    ".webp": "image",
    ".bmp": "image",
    ".tiff": "image",
    ".mp4": "video",
    ".mov": "video",
    ".avi": "video",
    ".mkv": "video",
    ".webm": "video",
    ".pdf": "doc",
    ".xlsx": "doc",
    ".xls": "doc",
    ".csv": "doc",
    ".json": "doc",
    ".txt": "doc",
}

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
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".xls": "application/vnd.ms-excel",
    ".csv": "text/csv",
    ".json": "application/json",
    ".txt": "text/plain",
}

# EXIF fields that are useful for inspection evidence without exposing GPS.
SAFE_EXIF_TAGS = {
    "Make",
    "Model",
    "DateTime",
    "DateTimeOriginal",
    "DateTimeDigitized",
    "Orientation",
    "Software",
    "FNumber",
    "ExposureTime",
    "ISOSpeedRatings",
    "FocalLength",
}


class StorageService:
    """Manages file storage, validation, integrity and metadata extraction."""

    def __init__(self, base_dir: Optional[str] = None):
        self.base_dir = Path(base_dir or settings.MEDIA_STORAGE_PATH).resolve()
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.max_size_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
        self.minio_bucket = settings.MINIO_BUCKET_NAME
        self._last_minio_attempt_ts: float = 0.0
        self._minio_retry_cooldown_s: float = 5.0
        self.minio_client = None
        self._get_minio_client(force=True)

    def _get_minio_client(self, force: bool = False):
        """Return an active MinIO client, lazily reconnecting when configured."""
        if getattr(settings, "STORAGE_BACKEND", "local").lower() != "minio":
            return None

        if self.minio_client is not None and not force:
            return self.minio_client

        now = time.monotonic()
        if not force and (now - self._last_minio_attempt_ts) < self._minio_retry_cooldown_s:
            return None

        self._last_minio_attempt_ts = now
        try:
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
                "Connected to MinIO at %s, bucket: '%s'",
                settings.MINIO_ENDPOINT,
                self.minio_bucket,
            )
            return self.minio_client
        except Exception as exc:
            logger.warning("Could not connect to MinIO: %s. Falling back to local storage.", exc)
            self.minio_client = None
            return None

    def _run_minio_op(self, op: Callable[[Any], T]) -> T:
        """Execute a MinIO operation and retry once after reconnecting."""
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
        """Sanitize filename to prevent traversal and filesystem corruption."""
        name = os.path.basename(filename)
        name = re.sub(r"[^\w\.-]", "_", name)
        return name or "file"

    @staticmethod
    def _to_minio_key(relative_path: str) -> str:
        """Map a relative path to its MinIO object key."""
        clean_key = relative_path.replace("\\", "/").lstrip("/")
        if clean_key.startswith(("inspections/", "chat/")):
            return clean_key
        return f"inspections/{clean_key}"

    def get_extension(self, filename: str) -> str:
        """Extract lowercase file extension."""
        _, ext = os.path.splitext(filename)
        return ext.lower()

    def validate_file_metadata(
        self,
        filename: str,
        content_type: Optional[str] = None,
    ) -> Tuple[str, str]:
        """Validate the extension and reject incompatible declared MIME types."""
        ext = self.get_extension(filename)
        if not ext or ext not in ALLOWED_EXTENSIONS:
            allowed = ", ".join(sorted(ALLOWED_EXTENSIONS.keys()))
            raise BadRequestError(
                message=f"Unsupported file format '{ext}'. Allowed extensions: {allowed}",
                detail={"filename": filename, "extension": ext, "allowed": allowed},
            )

        expected_mime = MIME_TYPE_MAPPING.get(ext, "application/octet-stream")
        declared_mime = (content_type or "").split(";")[0].strip().lower()

        # Browsers and API clients sometimes cannot determine a MIME type.
        # The file itself is validated separately using its content.
        if declared_mime and declared_mime != "application/octet-stream":
            compatible = declared_mime == expected_mime

            # Common equivalent declarations.
            if ext in (".jpg", ".jpeg"):
                compatible = declared_mime in ("image/jpeg", "image/pjpeg")
            elif ext == ".mkv":
                compatible = declared_mime in ("video/x-matroska", "video/mkv")
            elif ext == ".csv":
                compatible = declared_mime in ("text/csv", "application/csv", "text/plain")
            elif ext == ".txt":
                compatible = declared_mime in ("text/plain",)
            elif ext == ".json":
                compatible = declared_mime in ("application/json", "text/json")

            if not compatible:
                raise BadRequestError(
                    message="Declared MIME type does not match the file extension.",
                    detail={
                        "filename": filename,
                        "declared_mime_type": declared_mime,
                        "expected_mime_type": expected_mime,
                    },
                )

        return ALLOWED_EXTENSIONS[ext], expected_mime

    def _validate_file_content(self, path: Path, ext: str) -> None:
        """Validate file signatures or text structure against the extension."""
        try:
            with path.open("rb") as stream:
                header = stream.read(64)
        except OSError as exc:
            raise BadRequestError(
                message="Unable to read uploaded file.",
                detail={"error": str(exc)},
            )

        valid = False

        if ext in (".jpg", ".jpeg"):
            valid = header.startswith(b"\xff\xd8\xff")
        elif ext == ".png":
            valid = header.startswith(b"\x89PNG\r\n\x1a\n")
        elif ext == ".webp":
            valid = len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WEBP"
        elif ext == ".bmp":
            valid = header.startswith(b"BM")
        elif ext == ".tiff":
            valid = header.startswith((b"II*\x00", b"MM\x00*"))
        elif ext in (".mp4", ".mov"):
            valid = len(header) >= 8 and header[4:8] == b"ftyp"
        elif ext == ".avi":
            valid = len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"AVI "
        elif ext in (".mkv", ".webm"):
            valid = header.startswith(b"\x1a\x45\xdf\xa3")
        elif ext == ".pdf":
            valid = header.startswith(b"%PDF-")
        elif ext == ".xls":
            valid = header.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1")
        elif ext == ".xlsx":
            valid = header.startswith(b"PK\x03\x04")
            if valid:
                try:
                    with zipfile.ZipFile(path) as archive:
                        names = set(archive.namelist())
                        valid = (
                            "[Content_Types].xml" in names
                            and "xl/workbook.xml" in names
                        )
                except (OSError, zipfile.BadZipFile):
                    valid = False
        elif ext in (".csv", ".txt", ".json"):
            try:
                raw = path.read_bytes()
                decoded = raw.decode("utf-8-sig")
                valid = b"\x00" not in raw
                if ext == ".json" and valid:
                    json.loads(decoded)
            except (UnicodeDecodeError, json.JSONDecodeError, OSError):
                valid = False

        if not valid:
            raise BadRequestError(
                message="File content does not match the declared file format or is invalid.",
                detail={"extension": ext},
            )

    def _extract_image_metadata(self, path: Path) -> Dict[str, Any]:
        """Validate and extract image properties and selected safe EXIF fields."""
        metadata: Dict[str, Any] = {}

        try:
            # verify() checks file integrity without decoding the full image.
            with Image.open(path) as image:
                image.verify()

            # Reopen after verify() before reading image properties.
            with Image.open(path) as image:
                metadata.update({
                    "width": image.width,
                    "height": image.height,
                    "format": image.format,
                    "color_mode": image.mode,
                })

                try:
                    from PIL.ExifTags import TAGS

                    exif_data = image.getexif()
                    safe_exif: Dict[str, Any] = {}

                    for tag_id, value in exif_data.items():
                        tag_name = TAGS.get(tag_id, str(tag_id))
                        if tag_name not in SAFE_EXIF_TAGS:
                            continue

                        if isinstance(value, bytes):
                            value = value.decode("utf-8", errors="replace")
                        elif not isinstance(value, (str, int, float, bool)):
                            value = str(value)

                        safe_exif[tag_name] = value

                    if safe_exif:
                        metadata["exif"] = safe_exif
                except Exception as exc:
                    logger.debug("Could not extract EXIF metadata: %s", exc)

        except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
            raise BadRequestError(
                message="Uploaded image is corrupt or cannot be decoded.",
                detail={"error": str(exc)},
            )

        return metadata

    def _extract_video_metadata(self, path: Path) -> Dict[str, Any]:
        """Extract video properties using OpenCV when a decoder is available."""
        metadata: Dict[str, Any] = {}

        try:
            import cv2

            capture = cv2.VideoCapture(str(path))
            try:
                if not capture.isOpened():
                    return metadata

                fps = float(capture.get(cv2.CAP_PROP_FPS) or 0)
                frame_count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
                width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
                height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)

                if 0 < fps <= 240:
                    metadata["fps"] = round(fps, 3)
                if frame_count > 0:
                    metadata["frame_count"] = frame_count
                if width > 0:
                    metadata["width"] = width
                if height > 0:
                    metadata["height"] = height
                if fps > 0 and frame_count > 0:
                    metadata["duration_seconds"] = round(frame_count / fps, 3)
            finally:
                capture.release()

        except Exception as exc:
            logger.info("Video metadata extraction unavailable for %s: %s", path.name, exc)

        return metadata

    def _extract_pdf_metadata(self, path: Path) -> Dict[str, Any]:
        """Extract basic PDF properties using pypdf when available."""
        metadata: Dict[str, Any] = {}

        try:
            from pypdf import PdfReader

            reader = PdfReader(str(path), strict=False)
            if reader.is_encrypted:
                metadata["encrypted"] = True
                return metadata

            metadata["page_count"] = len(reader.pages)
            metadata["encrypted"] = False

            document_info = reader.metadata
            if document_info:
                for source_key, target_key in (
                    ("/Title", "title"),
                    ("/Author", "author"),
                    ("/Creator", "creator"),
                    ("/Producer", "producer"),
                ):
                    value = document_info.get(source_key)
                    if value:
                        metadata[target_key] = str(value)[:500]

        except ImportError:
            logger.info("pypdf is unavailable; skipping PDF metadata extraction.")
        except Exception as exc:
            raise BadRequestError(
                message="Uploaded PDF is corrupt or cannot be read.",
                detail={"error": str(exc)},
            )

        return metadata

    def _extract_metadata(self, path: Path, ext: str) -> Dict[str, Any]:
        """Extract metadata consistently for inspection and chat uploads."""
        metadata: Dict[str, Any] = {}

        if ext in (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tiff"):
            metadata.update(self._extract_image_metadata(path))
        elif ext in (".mp4", ".mov", ".avi", ".mkv", ".webm"):
            metadata.update(self._extract_video_metadata(path))
        elif ext == ".pdf":
            metadata.update(self._extract_pdf_metadata(path))
        elif ext == ".xlsx":
            try:
                with zipfile.ZipFile(path) as archive:
                    metadata["document_format"] = "xlsx"
                    metadata["sheet_count"] = sum(
                        1 for name in archive.namelist()
                        if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", name)
                    )
            except (OSError, zipfile.BadZipFile):
                raise BadRequestError(message="Uploaded XLSX file is corrupt.")

        return metadata

    def _save_uploaded_file(
        self,
        file: UploadFile,
        relative_path: str,
        target_path: Path,
        original_name: str,
        sanitized: str,
        media_type: str,
        mime_type: str,
        minio_key: str,
    ) -> Dict[str, Any]:
        """Shared storage pipeline for inspection and chat uploads."""
        hasher = hashlib.sha256()
        total_size = 0
        chunk_size = 1024 * 1024

        try:
            file.file.seek(0)
            with target_path.open("wb") as output:
                while True:
                    chunk = file.file.read(chunk_size)
                    if not chunk:
                        break

                    total_size += len(chunk)
                    if total_size > self.max_size_bytes:
                        raise BadRequestError(
                            message=(
                                f"File exceeds maximum allowed size of "
                                f"{settings.MAX_UPLOAD_SIZE_MB}MB."
                            ),
                            detail={
                                "max_size_mb": settings.MAX_UPLOAD_SIZE_MB,
                                "bytes_received": total_size,
                            },
                        )

                    hasher.update(chunk)
                    output.write(chunk)

            if total_size == 0:
                raise BadRequestError(message="Uploaded file is empty.")

            ext = self.get_extension(sanitized)
            self._validate_file_content(target_path, ext)

            metadata: Dict[str, Any] = {
                "sha256": hasher.hexdigest(),
                "original_filename": original_name,
                "storage_backend": "local",
            }
            metadata.update(self._extract_metadata(target_path, ext))

            if getattr(settings, "STORAGE_BACKEND", "local").lower() == "minio":
                try:
                    def _put(client: Any) -> None:
                        with target_path.open("rb") as data:
                            client.put_object(
                                bucket_name=self.minio_bucket,
                                object_name=minio_key,
                                data=data,
                                length=total_size,
                                content_type=mime_type,
                            )

                    self._run_minio_op(_put)
                    metadata["storage_backend"] = "minio"
                    metadata["minio_bucket"] = self.minio_bucket
                    metadata["minio_object_key"] = minio_key
                except Exception as exc:
                    logger.warning("Failed to stream file to MinIO: %s", exc)
                    metadata["storage_backend"] = "local"

            return {
                "relative_path": relative_path,
                "filename": original_name,
                "media_type": media_type,
                "mime_type": mime_type,
                "file_size_bytes": total_size,
                "metadata": metadata,
                "path": relative_path,
                "minio_key": minio_key,
                "sha256": hasher.hexdigest(),
                "type": media_type,
            }

        except Exception as exc:
            if target_path.exists():
                try:
                    target_path.unlink()
                except OSError:
                    pass

            if isinstance(exc, (BadRequestError, InternalServerError)):
                raise

            raise InternalServerError(
                message="Failed to validate or store uploaded file.",
                detail={"error": str(exc)},
            )

    def save_file_stream(
        self,
        file: UploadFile,
        inspection_id: uuid.UUID,
    ) -> Dict[str, Any]:
        """Save inspection media and extract validated metadata."""
        original_name = file.filename or "upload"
        sanitized = self.sanitize_filename(original_name)
        media_type, mime_type = self.validate_file_metadata(sanitized, file.content_type)

        subfolder = self.base_dir / str(inspection_id)
        subfolder.mkdir(parents=True, exist_ok=True)

        unique_filename = f"{uuid.uuid4().hex[:12]}_{sanitized}"
        target_path = subfolder / unique_filename
        relative_path = f"{inspection_id}/{unique_filename}"
        minio_key = f"inspections/{inspection_id}/{unique_filename}"

        return self._save_uploaded_file(
            file=file,
            relative_path=relative_path,
            target_path=target_path,
            original_name=original_name,
            sanitized=sanitized,
            media_type=media_type,
            mime_type=mime_type,
            minio_key=minio_key,
        )

    def save_chat_attachment(
        self,
        file: UploadFile,
        session_id: Optional[uuid.UUID] = None,
        owner_id: Optional[uuid.UUID] = None,
    ) -> Dict[str, Any]:
        """Save chat attachments and persist server-side ownership metadata."""
        if owner_id is None:
            raise BadRequestError(
                message="Chat attachments require an authenticated owner."
            )

        original_name = file.filename or "attachment"
        sanitized = self.sanitize_filename(original_name)
        media_type, mime_type = self.validate_file_metadata(sanitized, file.content_type)

        session_folder = str(session_id) if session_id else "general"
        subfolder = self.base_dir / "chat" / session_folder
        subfolder.mkdir(parents=True, exist_ok=True)

        attachment_id = uuid.uuid4()
        unique_filename = f"{uuid.uuid4().hex[:12]}_{sanitized}"
        target_path = subfolder / unique_filename
        relative_path = f"chat/{session_folder}/{unique_filename}"
        minio_key = relative_path

        result = self._save_uploaded_file(
            file=file,
            relative_path=relative_path,
            target_path=target_path,
            original_name=original_name,
            sanitized=sanitized,
            media_type=media_type,
            mime_type=mime_type,
            minio_key=minio_key,
        )

        try:
            self._write_chat_attachment_record(
                attachment_id=attachment_id,
                owner_id=owner_id,
                session_id=session_id,
                relative_path=relative_path,
                filename=original_name,
                media_type=media_type,
                mime_type=mime_type,
                size=int(result["file_size_bytes"]),
                sha256=result.get("sha256"),
            )
        except Exception:
            # Never leave an untracked file behind if metadata persistence fails.
            try:
                target_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise InternalServerError(
                message="Failed to persist chat attachment metadata."
            )

        result["id"] = str(attachment_id)
        result["session_id"] = str(session_id) if session_id else None
        return result

    def register_chat_attachment(
        self,
        relative_path: str,
        owner_id: uuid.UUID,
        session_id: Optional[uuid.UUID] = None,
        filename: Optional[str] = None,
        media_type: Optional[str] = None,
        mime_type: Optional[str] = None,
        size: Optional[int] = None,
        attachment_id: Optional[uuid.UUID] = None,
    ) -> Dict[str, Any]:
        """Register an already-stored chat file as an owned attachment."""
        # Ensure the supplied path is confined to the chat storage root.
        target = self.resolve_chat_attachment_path(relative_path)
        if not target.exists() or not target.is_file():
            raise BadRequestError(message="Chat attachment file does not exist.")

        resolved_media_type = media_type
        resolved_mime_type = mime_type
        if not resolved_media_type or not resolved_mime_type:
            detected_type, detected_mime = self.validate_file_metadata(target.name)
            resolved_media_type = resolved_media_type or detected_type
            resolved_mime_type = resolved_mime_type or detected_mime

        record_id = attachment_id or uuid.uuid4()
        self._write_chat_attachment_record(
            attachment_id=record_id,
            owner_id=owner_id,
            session_id=session_id,
            relative_path=relative_path.replace("\\", "/").lstrip("/"),
            filename=filename or target.name,
            media_type=resolved_media_type,
            mime_type=resolved_mime_type,
            size=int(size if size is not None else target.stat().st_size),
        )
        return {"id": str(record_id)}

    @property
    def _chat_attachment_index_dir(self) -> Path:
        return self.base_dir / "chat" / ".attachments"

    def _chat_attachment_record_path(self, attachment_id: uuid.UUID) -> Path:
        return self._chat_attachment_index_dir / f"{attachment_id}.json"

    def _write_chat_attachment_record(
        self,
        attachment_id: uuid.UUID,
        owner_id: uuid.UUID,
        session_id: Optional[uuid.UUID],
        relative_path: str,
        filename: str,
        media_type: str,
        mime_type: str,
        size: int,
        sha256: Optional[str] = None,
    ) -> None:
        """Write tamper-resistant server-side metadata for a chat attachment."""
        self._chat_attachment_index_dir.mkdir(parents=True, exist_ok=True)
        record = {
            "id": str(attachment_id),
            "owner_id": str(owner_id),
            "session_id": str(session_id) if session_id else None,
            "path": relative_path.replace("\\", "/").lstrip("/"),
            "filename": filename,
            "type": media_type,
            "mime_type": mime_type,
            "size": int(size),
            "sha256": sha256,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        record_path = self._chat_attachment_record_path(attachment_id)
        temp_path = record_path.with_suffix(".json.tmp")
        temp_path.write_text(json.dumps(record), encoding="utf-8")
        temp_path.replace(record_path)

    def load_chat_attachment_record(
        self, attachment_id: uuid.UUID
    ) -> Optional[Dict[str, Any]]:
        """Load persisted chat attachment metadata by server-issued ID."""
        try:
            record_path = self._chat_attachment_record_path(attachment_id)
            if not record_path.is_file():
                return None
            data = json.loads(record_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return None

        if not isinstance(data, dict) or not data.get("owner_id") or not data.get("path"):
            return None
        return data

    def resolve_chat_attachment_path(self, relative_path: str) -> Path:
        """Resolve a chat attachment path strictly inside the chat storage root."""
        clean_relative = relative_path.replace("\\", "/").lstrip("/")
        chat_root = (self.base_dir / "chat").resolve()
        target = (self.base_dir / clean_relative).resolve()

        try:
            target.relative_to(chat_root)
        except ValueError:
            raise BadRequestError(
                message="Invalid storage path: directory traversal detected.",
                detail={"path": relative_path},
            )

        return target

    def get_chat_attachment_path(self, relative_path: str) -> Path:
        """Resolve a chat attachment locally, retrieving it from MinIO if needed."""
        target = self.resolve_chat_attachment_path(relative_path)

        if not target.exists() or not target.is_file():
            if getattr(settings, "STORAGE_BACKEND", "local").lower() == "minio":
                try:
                    object_key = self._to_minio_key(relative_path)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    self._run_minio_op(
                        lambda client: client.fget_object(
                            self.minio_bucket, object_key, str(target)
                        )
                    )
                    if target.exists() and target.is_file():
                        return target
                except Exception as exc:
                    logger.warning(
                        "Could not retrieve chat attachment '%s' from MinIO: %s",
                        relative_path,
                        exc,
                    )

            raise BadRequestError(message="Chat attachment file does not exist.")

        return target

    def resolve_safe_path(self, relative_path: str) -> Path:
        """Resolve a relative path safely inside the configured storage directory."""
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

    def delete_file(self, relative_path: str) -> bool:
        """Delete a local file and its MinIO object when configured."""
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
                self._run_minio_op(
                    lambda client: client.remove_object(self.minio_bucket, object_key)
                )
                deleted = True
            except Exception:
                pass

        return deleted

    def file_exists(self, relative_path: str) -> bool:
        """Check local storage and MinIO for a file."""
        try:
            target = self.resolve_safe_path(relative_path)
            if target.exists() and target.is_file():
                return True
        except Exception:
            pass

        if getattr(settings, "STORAGE_BACKEND", "local").lower() == "minio":
            try:
                object_key = self._to_minio_key(relative_path)
                self._run_minio_op(
                    lambda client: client.stat_object(self.minio_bucket, object_key)
                )
                return True
            except Exception:
                pass

        return False

    def get_absolute_path(self, relative_path: str) -> Path:
        """Resolve a local path, downloading from MinIO if necessary."""
        target = self.resolve_safe_path(relative_path)

        if not target.exists() or not target.is_file():
            if getattr(settings, "STORAGE_BACKEND", "local").lower() == "minio":
                try:
                    object_key = self._to_minio_key(relative_path)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    self._run_minio_op(
                        lambda client: client.fget_object(
                            self.minio_bucket, object_key, str(target)
                        )
                    )
                    if target.exists() and target.is_file():
                        return target
                except Exception as exc:
                    logger.warning(
                        "Could not retrieve '%s' from MinIO: %s",
                        relative_path,
                        exc,
                    )

            raise BadRequestError(
                message="Target media file does not exist on storage.",
                detail={"path": relative_path},
            )

        return target

    def _ensure_minio_bucket(self) -> None:
        """Ensure the configured MinIO bucket exists."""
        client = self._get_minio_client()
        if client and not client.bucket_exists(self.minio_bucket):
            client.make_bucket(self.minio_bucket)

    def upload_local_file(
        self,
        local_path: Path | str,
        relative_path: str,
        content_type: str = "image/jpeg",
    ) -> Optional[str]:
        """Upload an existing local file to MinIO when configured."""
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
        except Exception as exc:
            logger.warning("Failed to upload '%s': %s", relative_path, exc)
            return None

    def get_presigned_url(
        self,
        relative_path: str,
        expiry_hours: int = 1,
    ) -> Optional[str]:
        """Generate a MinIO presigned download URL."""
        if getattr(settings, "STORAGE_BACKEND", "local").lower() != "minio":
            return None

        try:
            from datetime import timedelta

            object_key = self._to_minio_key(relative_path)
            return self._run_minio_op(
                lambda client: client.presigned_get_object(
                    self.minio_bucket,
                    object_key,
                    expires=timedelta(hours=expiry_hours),
                )
            )
        except Exception as exc:
            logger.warning("Could not generate presigned URL: %s", exc)
            return None


storage_service = StorageService()
