from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import socket
import time
from typing import Any, Callable, Dict, Optional, Tuple, TypeVar
import uuid
from fastapi import UploadFile
from PIL import ExifTags, Image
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
    ".xlsm": "doc",
    ".xls": "doc",
    ".csv": "doc",
    ".tsv": "doc",
    ".json": "doc",
    ".txt": "doc",
    ".md": "doc",
    ".log": "doc",
    ".rtf": "doc",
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
    ".xlsm": "application/vnd.ms-excel.sheet.macroEnabled.12",
    ".xls": "application/vnd.ms-excel",
    ".csv": "text/csv",
    ".tsv": "text/tab-separated-values",
    ".json": "application/json",
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".log": "text/plain",
    ".rtf": "application/rtf",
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

    @staticmethod
    def _to_float(val: Any) -> Optional[float]:
        """Convert EXIF IFDRational / tuple / numeric values safely to float."""
        try:
            if isinstance(val, tuple) and len(val) == 2 and val[1]:
                return float(val[0]) / float(val[1])
            return float(val)
        except Exception:
            return None

    @classmethod
    def _dms_to_decimal(cls, coords: Any, ref: Any) -> Optional[float]:
        """Convert EXIF GPS DMS (deg, min, sec) + hemisphere ref (N/S/E/W) into signed decimal degrees."""
        if not coords or len(coords) < 3:
            return None
        d = cls._to_float(coords[0])
        m = cls._to_float(coords[1])
        s = cls._to_float(coords[2])
        if d is None or m is None or s is None:
            return None
        dec = d + (m / 60.0) + (s / 3600.0)
        ref_str = str(ref or "").strip().upper()
        if ref_str in ("S", "W"):
            dec = -abs(dec)
        return round(dec, 6)

    @classmethod
    def _extract_image_exif(cls, img: Image.Image) -> Dict[str, Any]:
        """Extract device Make/Model, captured_at timestamp, and GPS coordinates from image EXIF tags."""
        extracted: Dict[str, Any] = {}
        try:
            exif = img.getexif()
            if not exif:
                return extracted

            tag_map = {ExifTags.TAGS.get(k, k): v for k, v in exif.items()}
            make = str(tag_map.get("Make") or "").strip()
            model = str(tag_map.get("Model") or "").strip()
            software = str(tag_map.get("Software") or "").strip()

            if make:
                extracted["device_make"] = make
            if model:
                extracted["device_model"] = model
            if software:
                extracted["device_software"] = software
            if model or make:
                if make and model and make.lower() not in model.lower():
                    extracted["exif_device"] = f"{make} {model}".strip()
                else:
                    extracted["exif_device"] = model or make

            # EXIF IFD (tag 0x8769) holds DateTimeOriginal / DateTimeDigitized
            dt_str = tag_map.get("DateTime")
            try:
                exif_ifd = exif.get_ifd(0x8769)
                if exif_ifd:
                    sub_map = {ExifTags.TAGS.get(k, k): v for k, v in exif_ifd.items()}
                    dt_str = sub_map.get("DateTimeOriginal") or sub_map.get("DateTimeDigitized") or dt_str
            except Exception:
                pass
            if dt_str:
                raw_dt = str(dt_str).strip()
                try:
                    parsed_dt = datetime.strptime(raw_dt, "%Y:%m:%d %H:%M:%S").replace(tzinfo=timezone.utc)
                    extracted["exif_captured_at"] = parsed_dt.isoformat()
                except ValueError:
                    extracted["exif_captured_at"] = raw_dt

            # GPS IFD (tag 0x8825)
            gps_raw = None
            try:
                gps_raw = exif.get_ifd(0x8825)
            except Exception:
                gps_raw = tag_map.get("GPSInfo")

            if isinstance(gps_raw, dict) and gps_raw:
                gps_tags = {ExifTags.GPSTAGS.get(k, k): v for k, v in gps_raw.items()}
                lat = cls._dms_to_decimal(gps_tags.get("GPSLatitude"), gps_tags.get("GPSLatitudeRef"))
                lng = cls._dms_to_decimal(gps_tags.get("GPSLongitude"), gps_tags.get("GPSLongitudeRef"))
                alt = cls._to_float(gps_tags.get("GPSAltitude"))
                if lat is not None and lng is not None:
                    gps_obj: Dict[str, Any] = {
                        "latitude": lat,
                        "longitude": lng,
                        "source": "exif",
                    }
                    if alt is not None:
                        alt_ref = gps_tags.get("GPSAltitudeRef")
                        gps_obj["altitude_m"] = round(-abs(alt) if alt_ref in (1, b"\x01") else alt, 2)
                    extracted["gps"] = gps_obj
                    extracted["gps_latitude"] = lat
                    extracted["gps_longitude"] = lng
        except Exception:
            pass
        return extracted

    @staticmethod
    def _infer_device_type(
        explicit_device: Optional[str],
        exif_info: Dict[str, Any],
        user_agent: Optional[str],
    ) -> str:
        """Resolve canonical device_type from explicit form value, EXIF camera tags, or HTTP User-Agent."""
        if explicit_device and str(explicit_device).strip():
            return str(explicit_device).strip()
        if exif_info.get("exif_device"):
            return str(exif_info["exif_device"])
        ua = (user_agent or "").lower()
        if "iphone" in ua or "ipad" in ua or "ios" in ua:
            return "mobile_ios"
        if "android" in ua:
            return "mobile_android"
        if "mobile" in ua:
            return "mobile_device"
        if any(tok in ua for tok in ("mozilla/", "chrome/", "safari/", "edg/", "firefox/")):
            return "desktop_browser"
        if ua:
            return "api_client"
        return "unknown"

    def save_file_stream(
        self,
        file: UploadFile,
        inspection_id: uuid.UUID,
        capture_metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Stream an uploaded file to disk with size checks, hashing, EXIF GPS/device & capture metadata extraction."""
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

        capture_info = capture_metadata or {}
        now_iso = datetime.now(timezone.utc).isoformat()
        metadata: Dict[str, Any] = {
            "sha256": hasher.hexdigest(),
            "original_filename": original_name,
            "uploaded_at": now_iso,
        }
        if capture_info.get("site_id"):
            metadata["site_id"] = str(capture_info["site_id"])
        if capture_info.get("company_id"):
            metadata["company_id"] = str(capture_info["company_id"])
        if capture_info.get("uploaded_by"):
            metadata["uploaded_by"] = str(capture_info["uploaded_by"])

        # Extract image dimensions, EXIF GPS coordinates, camera/device, and capture timestamp
        exif_info: Dict[str, Any] = {}
        if media_type == "image":
            try:
                with Image.open(target_path) as img:
                    metadata["width"] = img.width
                    metadata["height"] = img.height
                    metadata["format"] = img.format
                    metadata["color_mode"] = img.mode
                    exif_info = self._extract_image_exif(img)
                    metadata.update(exif_info)
            except Exception:
                # If Pillow cannot parse metadata, continue without crashing
                pass

        # Resolve device_type, captured_at, and GPS coordinates (explicit capture params override EXIF)
        metadata["device_type"] = self._infer_device_type(
            capture_info.get("device_type"),
            exif_info,
            capture_info.get("user_agent"),
        )
        metadata["captured_at"] = (
            capture_info.get("captured_at")
            or exif_info.get("exif_captured_at")
            or now_iso
        )

        req_lat = capture_info.get("gps_latitude")
        req_lng = capture_info.get("gps_longitude")
        if req_lat is not None and req_lng is not None:
            try:
                lat_val = round(float(req_lat), 6)
                lng_val = round(float(req_lng), 6)
                metadata["gps_latitude"] = lat_val
                metadata["gps_longitude"] = lng_val
                metadata["gps"] = {
                    "latitude": lat_val,
                    "longitude": lng_val,
                    "source": "client",
                }
            except (TypeError, ValueError):
                pass

        # Stream binary object into MinIO under inspections/<inspection_id>/ so originals,
        # annotated outputs, evidence snapshots, and JSON artifacts share the same folder.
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
            except ConnectionError as e:
                logger.debug(f"Using local storage fallback instead of MinIO stream: {e}")
                metadata["storage_backend"] = "local"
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
            if getattr(settings, "STORAGE_BACKEND", "local").lower() == "minio" and self._get_minio_client() is not None:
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
        except ConnectionError as e:
            logger.debug(f"Skipped MinIO sync for '{relative_path}' (local storage active): {e}")
            return None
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
        owner_id: Optional[uuid.UUID] = None,
    ) -> Dict[str, Any]:
        """Stream an uploaded multimodal chat attachment (photo, video, PDF, or Excel) to disk and MinIO."""
        if owner_id is None:
            raise BadRequestError(
                message="Chat attachments require an authenticated owner."
            )

        original_name = file.filename or "attachment"
        sanitized = self.sanitize_filename(original_name)
        media_type, mime_type = self.validate_file_metadata(sanitized, file.content_type)

        sess_folder = str(session_id) if session_id else "general"
        subfolder = self.base_dir / "chat" / sess_folder
        subfolder.mkdir(parents=True, exist_ok=True)

        attachment_id = uuid.uuid4()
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
        minio_synced = False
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
                minio_synced = True
            except ConnectionError as exc:
                logger.debug(f"Chat attachment '{minio_key}' stored locally (MinIO offline): {exc}")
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

        sha256_hex = hasher.hexdigest()
        try:
            self._write_chat_attachment_record(
                attachment_id=attachment_id,
                owner_id=owner_id,
                session_id=session_id,
                relative_path=relative_path,
                filename=original_name,
                media_type=media_type,
                mime_type=mime_type,
                size=total_size,
                sha256=sha256_hex,
            )
        except Exception:
            try:
                target_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise InternalServerError(message="Failed to persist chat attachment metadata.")

        return {
            "id": attachment_id,
            "filename": original_name,
            "type": friendly_type,
            "media_type": media_type,
            "mime_type": mime_type,
            "file_size_bytes": total_size,
            "path": relative_path,
            "minio_key": minio_key,
            "minio_bucket": self.minio_bucket,
            "storage_backend": "minio" if minio_synced else "local",
            "sha256": sha256_hex,
        }

    @property
    def _chat_attachment_index_dir(self) -> Path:
        return self.base_dir / "chat" / ".attachments"

    def _chat_attachment_record_path(self, attachment_id: uuid.UUID) -> Path:
        index_dir = self._chat_attachment_index_dir
        index_dir.mkdir(parents=True, exist_ok=True)
        return index_dir / f"{attachment_id}.json"

    def _write_chat_attachment_record(
        self,
        *,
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

    def load_chat_attachment_record(self, attachment_id: uuid.UUID) -> Optional[Dict[str, Any]]:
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
            if getattr(settings, "STORAGE_BACKEND", "local").lower() == "minio" and self._get_minio_client() is not None:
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
                    logger.warning("Could not retrieve chat attachment '%s' from MinIO: %s", relative_path, exc)
            raise BadRequestError(message="Chat attachment file does not exist.")
        return target

    @staticmethod
    def build_inline_preview_b64(
        file_path: Path | str,
        media_type: Optional[str] = None,
        *,
        max_dim: int = 960,
        quality: int = 76,
    ) -> Optional[str]:
        """Generate a compact JPEG base64 thumbnail for cross-host DB preview fallback."""
        import base64
        from io import BytesIO

        path_obj = Path(file_path)
        if not path_obj.is_file():
            return None

        ext = path_obj.suffix.lower()
        effective_type = (media_type or "").strip().lower()
        if not effective_type:
            if ext in {".mp4", ".mov", ".avi", ".mkv", ".webm"}:
                effective_type = "video"
            elif ext in {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tiff"}:
                effective_type = "image"

        img: Optional[Image.Image] = None
        try:
            if effective_type == "image":
                with Image.open(path_obj) as opened:
                    try:
                        img = ImageOps.exif_transpose(opened) if "ImageOps" in globals() else opened.copy()
                    except Exception:
                        img = opened.copy()
                    if img is None:
                        return None
                    if img.mode != "RGB":
                        img = img.convert("RGB")
            elif effective_type == "video":
                try:
                    import cv2  # type: ignore

                    cap = cv2.VideoCapture(str(path_obj))
                    try:
                        ok, frame = cap.read()
                    finally:
                        cap.release()
                    if ok and frame is not None:
                        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                        img = Image.fromarray(rgb)
                except Exception:
                    return None
            else:
                return None

            if img is None:
                return None

            for attempt_dim, attempt_q in ((max_dim, quality), (640, 62), (420, 55)):
                thumb = img.copy()
                thumb.thumbnail((attempt_dim, attempt_dim), Image.Resampling.LANCZOS)
                buf = BytesIO()
                thumb.save(buf, format="JPEG", quality=attempt_q, optimize=True)
                raw = buf.getvalue()
                if len(raw) <= 220_000 or attempt_dim == 420:
                    return base64.b64encode(raw).decode("ascii")
        except Exception:
            return None
        return None


# Singleton instance
storage_service = StorageService()
