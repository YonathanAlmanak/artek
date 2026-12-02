"""
Endpoints HTTP sécurisés du protocole de téléversement résumable et proxy streaming — Sous-cycle 3.3B.

Garanties :
- Protection CSRF Django standard maintenue sur toutes les mutations POST/PUT (zéro @csrf_exempt).
- Anti-IDOR strict côté serveur (401/403, zéro fuite inter-propriété ni exposition de clés internes).
- Codes HTTP structurés : 201 (nouvelle session), 200 (reprise / chunk / finalisation / stream),
  206 (Range Partial Content), 400 (JSON/UUID invalide), 401 (non authentifié), 403 (refusé),
  409 (SyncConflictError : CLOCK_SKEW, CHUNK_OFFSET_CONFLICT, OPERATION_ID_REUSED, CLIENT_SYNC_ID_CONFLICT),
  416 (Range hors bornes), 422 (ValidationError / MediaUploadError).
"""

import json
from functools import wraps
from typing import Any
from uuid import UUID

from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404, HttpRequest, HttpResponse, JsonResponse
from django.urls import reverse
from django.utils.dateparse import parse_datetime
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.accounts.policies import PERM_CONDUCT_VISIT, get_authorized_property_or_403
from apps.inspections.media_policies import (
    serialize_media_asset_for_user,
    stream_authorized_media_response,
)
from apps.inspections.media_storage import get_media_storage
from apps.inspections.media_upload_services import (
    MediaUploadError,
    finalize_media_upload,
    get_authorized_upload_session_or_403,
    init_media_upload,
    upload_media_chunk,
)
from apps.inspections.models import Capture, SyncConflictError
from apps.inspections.sync import SyncOutcome


def _require_authenticated_api_user(request: HttpRequest) -> JsonResponse | None:
    if not request.user.is_authenticated or not request.user.is_active:
        return JsonResponse(
            {"error": "Authentification requise.", "code": "AUTHENTICATION_REQUIRED"},
            status=401,
        )
    return None


def _parse_json_body(request: HttpRequest) -> dict[str, Any]:
    if not request.body:
        return {}
    try:
        data = json.loads(request.body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MediaUploadError("Corps JSON invalide.", code="INVALID_JSON") from exc
    if not isinstance(data, dict):
        raise MediaUploadError("Le corps JSON doit être un objet.", code="INVALID_JSON")
    return data


def _parse_uuid(value: Any, *, field_name: str, required: bool = True) -> UUID | None:
    if value in (None, ""):
        if required:
            raise MediaUploadError(f"Le champ '{field_name}' est obligatoire.", code="MISSING_FIELD")
        return None
    try:
        return UUID(str(value))
    except (ValueError, TypeError) as exc:
        raise MediaUploadError(f"UUID invalide pour '{field_name}'.", code="INVALID_UUID") from exc


def _parse_optional_int(value: Any, *, field_name: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise MediaUploadError(f"Le champ '{field_name}' doit être un entier.", code="INVALID_INT")
    return value


def _parse_optional_datetime(value: Any, *, field_name: str):
    if value in (None, ""):
        return None
    if not isinstance(value, str):
        raise MediaUploadError(
            f"Le champ '{field_name}' doit être une date ISO-8601.", code="INVALID_DATETIME"
        )
    parsed = parse_datetime(value)
    if parsed is None:
        raise MediaUploadError(
            f"Horodatage ISO-8601 invalide pour '{field_name}'.", code="INVALID_DATETIME"
        )
    return parsed


def _conflict_json_response(exc: SyncConflictError) -> JsonResponse:
    body: dict[str, Any] = {
        "error": exc.messages[0] if exc.messages else str(exc),
        "code": exc.code or "SYNC_CONFLICT",
        "server_state": exc.server_state,
    }
    if "expected_offset" in exc.server_state:
        body["expected_offset"] = exc.server_state["expected_offset"]
    return JsonResponse(body, status=409)


def _validation_json_response(exc: ValidationError) -> JsonResponse:
    if isinstance(exc, MediaUploadError):
        body: dict[str, Any] = {
            "error": exc.messages[0] if exc.messages else str(exc),
            "code": exc.error_code,
            **exc.details,
        }
        return JsonResponse(body, status=422)
    return JsonResponse(
        {
            "error": exc.messages[0] if exc.messages else str(exc),
            "code": getattr(exc, "code", None) or "VALIDATION_ERROR",
            "details": exc.message_dict if hasattr(exc, "message_dict") else exc.messages,
        },
        status=422,
    )


def _json_safe_media_dict(serialized: dict[str, Any]) -> dict[str, Any]:
    out = dict(serialized)
    captured = out.get("client_captured_at")
    if hasattr(captured, "isoformat"):
        out["client_captured_at"] = captured.isoformat()
    return out


def _authenticated_json_api(view_fn):
    """Factorise authentification 401 et traduction uniforme des erreurs métier/RBAC en JSON."""

    @wraps(view_fn)
    def _wrapped(request: HttpRequest, *args, **kwargs) -> HttpResponse:
        unauth = _require_authenticated_api_user(request)
        if unauth is not None:
            return unauth
        try:
            return view_fn(request, *args, **kwargs)
        except Http404:
            return JsonResponse({"error": "Ressource introuvable.", "code": "NOT_FOUND"}, status=404)
        except PermissionDenied as exc:
            return JsonResponse({"error": str(exc), "code": "PERMISSION_DENIED"}, status=403)
        except SyncConflictError as exc:
            return _conflict_json_response(exc)
        except ValidationError as exc:
            return _validation_json_response(exc)

    return _wrapped


@require_POST
@_authenticated_json_api
def media_upload_init_view(request: HttpRequest) -> HttpResponse:
    """POST /api/media/uploads/init/ — Phase 1 : initialise ou reprend un téléversement résumable."""
    payload = _parse_json_body(request)
    property_id = _parse_uuid(payload.get("property_id"), field_name="property_id")
    # Contrôle RBAC PERM_CONDUCT_VISIT immédiat (empêche tout oracle d'existence sur capture_id)
    prop = get_authorized_property_or_403(
        request.user,
        property_id,
        required_permission=PERM_CONDUCT_VISIT,
        allow_contractor=False,
    )

    capture_id = _parse_uuid(payload.get("capture_id"), field_name="capture_id", required=False)
    capture_client_sync_id = _parse_uuid(
        payload.get("capture_client_sync_id"),
        field_name="capture_client_sync_id",
        required=False,
    )
    capture_obj = None
    if capture_id is not None:
        capture_obj = Capture.objects.filter(pk=capture_id, property=prop).first()
        if capture_obj is None:
            raise MediaUploadError("Capture introuvable pour cette propriété.", code="CAPTURE_NOT_FOUND")

    operation_id = _parse_uuid(payload.get("operation_id"), field_name="operation_id")
    client_sync_id = _parse_uuid(payload.get("client_sync_id"), field_name="client_sync_id")
    file_size_bytes = _parse_optional_int(
        payload.get("file_size_bytes"), field_name="file_size_bytes"
    )
    if file_size_bytes is None:
        raise MediaUploadError("Le champ 'file_size_bytes' est obligatoire.", code="MISSING_FIELD")

    result = init_media_upload(
        actor=request.user,
        prop=prop,
        operation_id=operation_id,
        client_sync_id=client_sync_id,
        capture=capture_obj,
        capture_client_sync_id=capture_client_sync_id,
        media_kind=str(payload.get("media_kind", "")),
        original_filename=str(payload.get("original_filename", "")),
        mime_type=str(payload.get("mime_type", "")),
        file_size_bytes=file_size_bytes,
        expected_sha256=str(payload.get("expected_sha256", "")),
        storage=get_media_storage(),
        client_captured_at=_parse_optional_datetime(
            payload.get("client_captured_at"), field_name="client_captured_at"
        ),
        sort_order=_parse_optional_int(payload.get("sort_order"), field_name="sort_order") or 0,
        duration_ms=_parse_optional_int(payload.get("duration_ms"), field_name="duration_ms"),
        width=_parse_optional_int(payload.get("width"), field_name="width"),
        height=_parse_optional_int(payload.get("height"), field_name="height"),
        chunk_size_bytes=_parse_optional_int(
            payload.get("chunk_size_bytes"), field_name="chunk_size_bytes"
        ),
    )

    status_code = 201 if result.status == SyncOutcome.CREATED else 200
    return JsonResponse(
        {
            "status": str(result.status),
            "session_id": str(result.session.id) if result.session else None,
            "media_asset_id": str(result.media_asset.id),
            "capture_id": str(result.capture.id),
            "expected_offset": result.expected_offset,
            "bytes_received": result.expected_offset,
            "expected_size_bytes": result.media_asset.file_size_bytes,
            "chunk_size_bytes": result.chunk_size_bytes,
            "resumed": result.resumed,
            "already_verified": result.already_verified,
            "expires_at": result.session.expires_at.isoformat() if result.session else None,
        },
        status=status_code,
    )


@require_GET
@_authenticated_json_api
def media_upload_status_view(request: HttpRequest, session_id: UUID) -> HttpResponse:
    """GET /api/media/uploads/<uuid:session_id>/ — Consulte l'offset de reprise d'une session."""
    session = get_authorized_upload_session_or_403(request.user, session_id)
    return JsonResponse(
        {
            "session_id": str(session.id),
            "media_asset_id": str(session.media_asset_id) if session.media_asset_id else None,
            "capture_id": str(session.capture_id),
            "status": session.status,
            "bytes_received": session.bytes_received,
            "expected_offset": session.bytes_received,
            "expected_size_bytes": session.expected_size_bytes,
            "chunk_size_bytes": session.chunk_size_bytes,
            "chunks_received": session.chunks_received,
            "expires_at": session.expires_at.isoformat(),
        },
        status=200,
    )


@require_http_methods(["PUT"])
@_authenticated_json_api
def media_upload_chunk_view(request: HttpRequest, session_id: UUID) -> HttpResponse:
    """PUT /api/media/uploads/<uuid:session_id>/chunks/ — Phase 2 : écrit un bloc binaire."""
    raw_offset = request.META.get("HTTP_X_UPLOAD_OFFSET") or request.GET.get("offset")
    if raw_offset is None or str(raw_offset).strip() == "":
        raise MediaUploadError("L'en-tête X-Upload-Offset est obligatoire.", code="MISSING_OFFSET")
    try:
        offset = int(str(raw_offset).strip())
    except ValueError as exc:
        raise MediaUploadError("X-Upload-Offset doit être un entier.", code="INVALID_OFFSET") from exc

    chunk_sha256 = request.META.get("HTTP_X_CHUNK_SHA256")
    result = upload_media_chunk(
        actor=request.user,
        session_id=session_id,
        offset=offset,
        chunk_bytes=request.body,
        storage=get_media_storage(),
        chunk_sha256=chunk_sha256,
    )

    return JsonResponse(
        {
            "session_id": str(result.session.id),
            "bytes_received": result.bytes_received,
            "expected_offset": result.bytes_received,
            "expected_size_bytes": result.expected_size_bytes,
            "remaining_bytes": result.remaining_bytes,
            "is_complete": result.is_complete,
            "duplicate_chunk": result.duplicate_chunk,
        },
        status=200,
    )


@require_POST
@_authenticated_json_api
def media_upload_finalize_view(request: HttpRequest, session_id: UUID) -> HttpResponse:
    """POST /api/media/uploads/<uuid:session_id>/finalize/ — Phase 3 : vérifie et finalise."""
    payload = _parse_json_body(request)
    operation_id = _parse_uuid(payload.get("operation_id"), field_name="operation_id")
    sync_result = finalize_media_upload(
        actor=request.user,
        session_id=session_id,
        operation_id=operation_id,
        storage=get_media_storage(),
        client_captured_at=_parse_optional_datetime(
            payload.get("client_captured_at"), field_name="client_captured_at"
        ),
        metadata=payload.get("metadata"),
    )
    serialized_asset = _json_safe_media_dict(
        serialize_media_asset_for_user(request.user, sync_result.obj)
    )

    return JsonResponse(
        {
            "status": str(sync_result.status),
            "entity_type": str(sync_result.entity_type),
            "operation_id": sync_result.operation_id,
            "revision": sync_result.revision,
            "verified_sha256": sync_result.obj.sha256,
            "media_asset": serialized_asset,
            "stream_url": reverse(
                "inspections:media-stream", kwargs={"media_asset_id": sync_result.obj.id}
            ),
        },
        status=200,
    )


@require_GET
def media_asset_stream_view(request: HttpRequest, media_asset_id: UUID) -> HttpResponse:
    """GET /media/<uuid:media_asset_id>/stream/ — Proxy streaming anti-IDOR avec HTTP Range."""
    if not request.user.is_authenticated or not request.user.is_active:
        return HttpResponse(status=403)
    try:
        return stream_authorized_media_response(
            request,
            media_asset_id,
            storage=get_media_storage(),
        )
    except PermissionDenied:
        return HttpResponse(status=403)
