"""OpenAPI specification enrichment ensuring every endpoint includes request/response examples and uniform ErrorResponse docs."""

from typing import Any, Dict
from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi

_UUID_SAMPLE = "3fa85f64-5717-4562-b3fc-2c963f66afa6"
_TS_SAMPLE = "2026-12-07T10:30:00Z"

_ERROR_EXAMPLES: Dict[str, Dict[str, Any]] = {
    "400": {
        "description": "Bad Request / Quality Gate Rejection",
        "code": "BAD_REQUEST",
        "message": "Invalid input or media rejected by quality gate.",
        "detail": None,
    },
    "401": {
        "description": "Unauthorized",
        "code": "UNAUTHORIZED",
        "message": "Missing or invalid Bearer authentication token.",
        "detail": None,
    },
    "403": {
        "description": "Forbidden",
        "code": "FORBIDDEN",
        "message": "Insufficient role permissions or site access denied.",
        "detail": None,
    },
    "404": {
        "description": "Not Found",
        "code": "NOT_FOUND",
        "message": "Requested resource was not found.",
        "detail": None,
    },
    "422": {
        "description": "Input Validation Error",
        "code": "VALIDATION_ERROR",
        "message": "Input validation failed. Please check the requested fields.",
        "detail": [{"field": "payload", "issue": "Field required", "type": "missing"}],
    },
    "500": {
        "description": "Internal Server Error",
        "code": "INTERNAL_SERVER_ERROR",
        "message": "An unexpected server error occurred. Please contact the administrator.",
        "detail": None,
    },
}

# Explicit response examples for endpoints with untyped dicts, binary streams, or 204 responses
_CUSTOM_RESPONSE_EXAMPLES: Dict[str, Dict[str, Any]] = {
    "GET /api/v1/health/live": {
        "media_type": "application/json",
        "schema": {"type": "object"},
        "example": {"status": "alive", "uptime_seconds": 142.8},
    },
    "GET /api/v1/health/ready": {
        "media_type": "application/json",
        "schema": {"type": "object"},
        "example": {"status": "ready", "database": "postgresql", "latency_ms": 8.4},
    },
    "DELETE /api/v1/chat/sessions/{session_id}": {
        "media_type": "application/json",
        "schema": {"type": "object", "nullable": True},
        "example": None,
    },
    "GET /api/v1/chat/attachments/{attachment_id}": {
        "media_type": "application/octet-stream",
        "schema": {"type": "string", "format": "binary"},
        "example": "<binary attachment stream (image, video, Excel, or supervisor-only PDF)>",
    },
    "POST /api/v1/media/detect-direct": {
        "media_type": "application/json",
        "schema": {"type": "object"},
        "example": {
            "media_id": _UUID_SAMPLE,
            "filename": "warehouse_bay_01.jpg",
            "width": 1280,
            "height": 720,
            "total_detections": 2,
            "detections": [
                {"class_name": "person", "confidence": 0.94, "bbox": [120.0, 45.0, 310.0, 410.0]},
                {"class_name": "safety-helmet", "confidence": 0.91, "bbox": [185.0, 48.0, 245.0, 110.0]},
            ],
            "annotated_image_base64": "data:image/jpeg;base64,/9j/4AAQSkZJRgABAQ...",
        },
    },
    "GET /api/v1/media/{media_id}/download": {
        "media_type": "application/octet-stream",
        "schema": {"type": "string", "format": "binary"},
        "example": "<binary original uploaded media stream>",
    },
    "GET /api/v1/media/{media_id}/annotated": {
        "media_type": "image/jpeg",
        "schema": {"type": "string", "format": "binary"},
        "example": "<binary annotated JPEG image with bounding boxes>",
    },
    "POST /api/v1/policies/upload": {
        "media_type": "application/json",
        "schema": {"type": "object"},
        "example": {
            "success": True,
            "policy_id": _UUID_SAMPLE,
            "title": "Warehouse Safety Policy",
            "source_file": "Warehouse_Safety_Policy.pdf",
            "pages_extracted": 12,
            "chunks_stored": 42,
        },
    },
    "GET /api/v1/policies/documents/{doc_id}/file": {
        "media_type": "application/pdf",
        "schema": {"type": "string", "format": "binary"},
        "example": "%PDF-1.4 <binary uploaded document PDF stream>",
    },
    "GET /api/v1/policies/documents/{doc_id}/content": {
        "media_type": "application/json",
        "schema": {"type": "object"},
        "example": {
            "id": _UUID_SAMPLE,
            "title": "Forklift Safety Supplement",
            "source_file": "Forklift_Safety_Supplement.pdf",
            "description": "Uploaded operational addendum",
            "sections": [{"heading": "1. Speed Limits", "page": 1, "text": "Forklifts must not exceed 10 km/h."}],
            "full_text": "### 1. Speed Limits (Page 1)\nForklifts must not exceed 10 km/h.",
        },
    },
    "DELETE /api/v1/policies/documents/{doc_id}": {
        "media_type": "application/json",
        "schema": {"type": "object"},
        "example": {
            "success": True,
            "found": True,
            "deleted_id": _UUID_SAMPLE,
            "message": "Uploaded document, chunks, and stored files were permanently deleted.",
        },
    },
    "GET /api/v1/policies/{policy_id}/file": {
        "media_type": "application/pdf",
        "schema": {"type": "string", "format": "binary"},
        "example": "%PDF-1.4 <binary policy handbook PDF stream>",
    },
    "GET /api/v1/policies/{policy_id}": {
        "media_type": "application/json",
        "schema": {"type": "object"},
        "example": {
            "id": _UUID_SAMPLE,
            "title": "Warehouse Safety Policy",
            "source_file": "Warehouse_Safety_Policy.pdf",
            "policy_type": "warehouse",
            "status": "active",
            "chunk_count": 42,
        },
    },
    "GET /api/v1/policies/{policy_id}/chunks": {
        "media_type": "application/json",
        "schema": {"type": "object"},
        "example": {
            "policy_id": _UUID_SAMPLE,
            "total": 1,
            "chunks": [
                {
                    "chunk_id": _UUID_SAMPLE,
                    "source_file": "Warehouse_Safety_Policy.pdf",
                    "page_number": 2,
                    "section_heading": "2.1 PPE Requirements",
                    "content": "Safety helmets are mandatory in all warehouse operational zones.",
                }
            ],
        },
    },
    "GET /api/v1/policies/{policy_id}/document": {
        "media_type": "application/json",
        "schema": {"type": "object"},
        "example": {
            "id": _UUID_SAMPLE,
            "title": "Warehouse Safety Policy",
            "source_file": "Warehouse_Safety_Policy.pdf",
            "sections": [{"heading": "2.1 PPE Requirements", "page": 2, "text": "Safety helmets are mandatory."}],
        },
    },
    "DELETE /api/v1/policies/{policy_id}": {
        "media_type": "application/json",
        "schema": {"type": "object"},
        "example": {"success": True, "deleted_id": _UUID_SAMPLE, "message": "Policy deleted."},
    },
    "GET /api/v1/reports/{report_id}/download": {
        "media_type": "application/pdf",
        "schema": {"type": "string", "format": "binary"},
        "example": "%PDF-1.4 <binary inspection compliance report PDF>",
    },
    "GET /api/v1/reports/files/{filename}": {
        "media_type": "application/pdf",
        "schema": {"type": "string", "format": "binary"},
        "example": "%PDF-1.4 <binary generated agent report PDF>",
    },
}


def _sample_by_field_name(name: str, prop: Dict[str, Any]) -> Any:
    low = (name or "").lower()
    if "enum" in prop and prop["enum"]:
        return prop["enum"][0]
    if prop.get("default") not in (None, ""):
        return prop["default"]
    fmt = prop.get("format")
    if fmt == "uuid" or low == "id" or low.endswith("_id"):
        return _UUID_SAMPLE
    if fmt == "date-time" or low.endswith("_at") or "timestamp" in low:
        return _TS_SAMPLE
    if fmt == "email" or "email" in low:
        return "manager@sitesense.io"
    if fmt == "binary" or low in ("file", "files"):
        return "<binary file>"
    if "password" in low:
        return "SiteSense@2026"
    if "token" in low:
        return "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.sitesense-sample-token"
    if "bbox" in low or "bounding_box" in low or "coordinates" in low or "points" in low:
        return [120.0, 45.0, 310.0, 410.0]
    if "role" in low:
        return "manager"
    if "status" in low:
        return "completed"
    if "severity" in low:
        return "major"
    if "confidence" in low or "score" in low or "rate" in low:
        return 0.92
    if "page" in low:
        return 2
    if "limit" in low:
        return 50
    if "offset" in low or "count" in low or "total" in low:
        return 1
    if "url" in low:
        return "/api/v1/media/3fa85f64-5717-4562-b3fc-2c963f66afa6/download"
    if "path" in low:
        return "media_storage/warehouse_bay_01.jpg"
    if "file_name" in low or "filename" in low or "source_file" in low:
        return "warehouse_bay_01.jpg"
    if "route" in low:
        return "policy"
    if "clause" in low:
        return "Clause 4.2 - Walkway Clearances"
    if "title" in low:
        return "Warehouse Compliance Inspection"
    if "name" in low:
        return "Regional Distribution Center"
    if "query" in low or "question" in low or "content" in low:
        return "What are the mandatory PPE rules in warehouse operational zones?"
    if "description" in low or "notes" in low or "summary" in low or "message" in low:
        return "Automated compliance verification completed against active warehouse policy standards."
    return None


def _build_example(schema_obj: Any, components: Dict[str, Any], field_name: str = "", depth: int = 0) -> Any:
    """Recursively constructs a schema-valid JSON example from an OpenAPI schema node."""
    if not isinstance(schema_obj, dict) or depth > 4:
        return {}
    if "example" in schema_obj:
        return schema_obj["example"]
    if "examples" in schema_obj and isinstance(schema_obj["examples"], list) and schema_obj["examples"]:
        return schema_obj["examples"][0]

    if "$ref" in schema_obj:
        ref_name = schema_obj["$ref"].split("/")[-1]
        target = components.get(ref_name, {})
        return _build_example(target, components, field_name=field_name, depth=depth + 1)

    for comb_key in ("anyOf", "oneOf"):
        if comb_key in schema_obj and isinstance(schema_obj[comb_key], list):
            non_null = [s for s in schema_obj[comb_key] if s.get("type") != "null"]
            chosen = non_null[0] if non_null else schema_obj[comb_key][0]
            return _build_example(chosen, components, field_name=field_name, depth=depth + 1)

    if "allOf" in schema_obj and isinstance(schema_obj["allOf"], list):
        merged: Dict[str, Any] = {}
        for part in schema_obj["allOf"]:
            val = _build_example(part, components, field_name=field_name, depth=depth + 1)
            if isinstance(val, dict):
                merged.update(val)
            else:
                return val
        return merged

    if schema_obj.get("type") == "array":
        hinted = _sample_by_field_name(field_name, schema_obj)
        if isinstance(hinted, list):
            return hinted
        item_schema = schema_obj.get("items", {})
        if depth >= 4:
            return []
        return [_build_example(item_schema, components, field_name=field_name, depth=depth + 1)]

    if schema_obj.get("type") == "object" or "properties" in schema_obj:
        props = schema_obj.get("properties", {})
        if not props:
            add_props = schema_obj.get("additionalProperties")
            if isinstance(add_props, dict):
                return {"key": _build_example(add_props, components, depth=depth + 1)}
            return {"status": "ok"}
        result: Dict[str, Any] = {}
        for prop_name, prop_schema in props.items():
            hint = _sample_by_field_name(prop_name, prop_schema if isinstance(prop_schema, dict) else {})
            if hint is not None and not (isinstance(prop_schema, dict) and ("$ref" in prop_schema or prop_schema.get("type") == "object")):
                result[prop_name] = hint
            else:
                result[prop_name] = _build_example(prop_schema, components, field_name=prop_name, depth=depth + 1)
        return result

    hint = _sample_by_field_name(field_name, schema_obj)
    if hint is not None:
        return hint

    typ = schema_obj.get("type")
    if typ == "integer":
        return 1
    if typ == "number":
        return 0.95
    if typ == "boolean":
        return True
    if typ == "null":
        return None
    return "example"


def _error_response_entry(status_code: str) -> Dict[str, Any]:
    meta = _ERROR_EXAMPLES[status_code]
    return {
        "description": meta["description"],
        "content": {
            "application/json": {
                "schema": {"$ref": "#/components/schemas/ErrorResponse"},
                "example": {
                    "error": {
                        "code": meta["code"],
                        "message": meta["message"],
                        "detail": meta["detail"],
                    }
                },
            }
        },
    }


def configure_openapi(app: FastAPI) -> None:
    """Attach custom OpenAPI schema generator populating examples and uniform error responses."""

    def custom_openapi() -> Dict[str, Any]:
        if app.openapi_schema:
            return app.openapi_schema

        spec = get_openapi(
            title=app.title,
            version=app.version,
            description=app.description,
            tags=app.openapi_tags,
            routes=app.routes,
        )
        schemas = spec.setdefault("components", {}).setdefault("schemas", {})

        # Ensure uniform ErrorResponse schema exists cleanly and remove default HTTPValidationError noise
        if "ErrorResponse" not in schemas:
            schemas["ErrorDetail"] = {
                "type": "object",
                "required": ["code", "message"],
                "properties": {
                    "code": {"type": "string"},
                    "message": {"type": "string"},
                    "detail": {"nullable": True},
                },
            }
            schemas["ErrorResponse"] = {
                "type": "object",
                "required": ["error"],
                "properties": {"error": {"$ref": "#/components/schemas/ErrorDetail"}},
            }
        schemas.pop("HTTPValidationError", None)
        schemas.pop("ValidationError", None)

        for path, methods in spec.get("paths", {}).items():
            has_path_param = "{" in path
            for method, operation in methods.items():
                m_upper = method.upper()
                if m_upper not in ("GET", "POST", "PUT", "PATCH", "DELETE"):
                    continue
                op_key = f"{m_upper} {path}"

                # 1. Request body example (JSON and multipart/form-data)
                rb = operation.get("requestBody")
                if isinstance(rb, dict):
                    for ct, media_obj in rb.get("content", {}).items():
                        if "example" not in media_obj and "examples" not in media_obj:
                            media_obj["example"] = _build_example(media_obj.get("schema", {}), schemas)

                # 2. 2xx response examples
                responses = operation.setdefault("responses", {})
                for status_code, resp_obj in responses.items():
                    if not str(status_code).startswith("2"):
                        continue
                    content = resp_obj.setdefault("content", {})
                    if not content:
                        custom = _CUSTOM_RESPONSE_EXAMPLES.get(op_key)
                        if custom:
                            content[custom["media_type"]] = {
                                "schema": custom["schema"],
                                "example": custom["example"],
                            }
                        else:
                            content["application/json"] = {
                                "schema": {"type": "object"},
                                "example": {"success": True},
                            }
                    else:
                        for ct, media_obj in content.items():
                            if "example" not in media_obj and "examples" not in media_obj:
                                custom = _CUSTOM_RESPONSE_EXAMPLES.get(op_key)
                                if custom and not media_obj.get("schema"):
                                    media_obj["schema"] = custom["schema"]
                                    media_obj["example"] = custom["example"]
                                elif custom and op_key in _CUSTOM_RESPONSE_EXAMPLES:
                                    media_obj["example"] = custom["example"]
                                else:
                                    media_obj["example"] = _build_example(media_obj.get("schema", {}), schemas)

                # 3. Standard uniform ErrorResponse schema for 4xx/5xx responses
                if "422" in responses or rb or has_path_param:
                    responses["422"] = _error_response_entry("422")
                if not path.startswith("/api/v1/health") and path not in ("/api/v1/auth/login", "/api/v1/auth/refresh", "/api/v1/auth/logout"):
                    responses.setdefault("401", _error_response_entry("401"))
                    responses.setdefault("403", _error_response_entry("403"))
                if has_path_param:
                    responses.setdefault("404", _error_response_entry("404"))
                if m_upper in ("POST", "PUT", "PATCH"):
                    responses.setdefault("400", _error_response_entry("400"))
                responses.setdefault("500", _error_response_entry("500"))

        app.openapi_schema = spec
        return app.openapi_schema

    app.openapi = custom_openapi  # type: ignore[method-assign]
