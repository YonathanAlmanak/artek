"""
Politiques d'accès anti-IDOR, projections allow-list et proxy de streaming média — Sous-cycle 3.3A.

Garanties :
- Aucun chemin de stockage interne (original_storage_key, storage_backend, dérivés) ni code de
  référence interne exposé dans les projections destinées aux propriétaires/occupants.
- Isolation stricte des médias par VisitPublishedSnapshot : pendant une correction TO_REVIEW,
  le propriétaire conserve l'accès aux médias figés dans le dernier snapshot publié et reçoit 403
  sur tout média brouillon non encore revalidé.
- Compatibilité descendante totale avec les anciens VisitPublishedSnapshot dépourvus de la clé
  media_assets_payload (fail-closed : 0 média exposé implicitement, aucune erreur KeyError).
- Proxy streaming sécurisé avec HTTP Range (206 Partial Content), X-Content-Type-Options: nosniff,
  Accept-Ranges: bytes et Cache-Control: private, no-store sur médias internes.
"""

import re
from collections.abc import Iterator
from typing import Any
from uuid import UUID

from django.core.exceptions import PermissionDenied
from django.db.models import Q, QuerySet
from django.http import HttpRequest, HttpResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404
from django.utils.dateparse import parse_datetime

from apps.accounts.models import User
from apps.accounts.policies import (
    can_view_internal_notes,
    get_membership,
    is_artefact_admin,
)
from apps.core.models import RoleCode, VisibilityLevel
from apps.inspections.media_storage import MediaStorageBackend
from apps.inspections.models import (
    Capture,
    MediaAsset,
    MediaUploadStatus,
    Visit,
    VisitPublishedSnapshot,
    VisitStatus,
)
from apps.inspections.policies import (
    OWNER_VISIBLE_LEVELS,
    latest_published_snapshot,
    visit_queryset_for_user,
)
from apps.properties.models import Property

STREAM_CHUNK_SIZE = 64 * 1024
_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")


def _extract_snapshot_media_items(snapshot: VisitPublishedSnapshot) -> list[dict[str, Any]]:
    """
    Extrait de manière rétrocompatible l'allow-list media_assets_payload d'un snapshot.
    Les anciens snapshots (pré-3.3A) sans cette clé retournent [] sans erreur (fail-closed).
    """
    vp = snapshot.visit_payload if isinstance(snapshot.visit_payload, dict) else {}
    raw_items = vp.get("media_assets_payload")
    if not isinstance(raw_items, list):
        return []
    return [item for item in raw_items if isinstance(item, dict) and "id" in item]


def _deserialize_snapshot_media_item(item: dict[str, Any]) -> dict[str, Any]:
    """Projection allow-list d'une entrée média figée dans VisitPublishedSnapshot."""
    captured_at = item.get("client_captured_at")
    return {
        "id": item["id"],
        "capture_id": item.get("capture_id"),
        "property_id": item.get("property_id"),
        "visit_id": item.get("visit_id"),
        "inspection_point_id": item.get("inspection_point_id"),
        "inspection_point_code": item.get("inspection_point_code"),
        "observation_id": item.get("observation_id"),
        "media_kind": item.get("media_kind"),
        "mime_type": item.get("mime_type"),
        "file_size_bytes": item.get("file_size_bytes"),
        "sort_order": item.get("sort_order", 0),
        "visibility": item.get("visibility"),
        "duration_ms": item.get("duration_ms"),
        "width": item.get("width"),
        "height": item.get("height"),
        "client_captured_at": (
            parse_datetime(captured_at) if isinstance(captured_at, str) else captured_at
        ),
    }


def capture_queryset_for_user(user: User, prop: Property) -> QuerySet[Capture]:
    """
    Filtre les captures d'une propriété selon le rôle :
    - Admin / Intendant habilité : toutes les captures de la propriété.
    - Fournisseur / Non habilité : aucune capture.
    - Propriétaire / Occupant : uniquement captures ayant au moins un média autorisé ou
      explicitement partageables hors visite (jamais INTERNAL_ONLY).
    """
    if not user.is_authenticated or not user.is_active:
        return Capture.objects.none()

    base_qs = Capture.objects.select_related(
        "property",
        "visit",
        "building",
        "space",
        "component",
        "equipment",
        "inspection_point",
        "observation",
        "captured_by",
    ).filter(property=prop)

    if is_artefact_admin(user) or can_view_internal_notes(user, prop):
        return base_qs

    membership = get_membership(user, prop)
    if membership is None or membership.role.code == RoleCode.CONTRACTOR:
        return Capture.objects.none()

    allowed_media_capture_ids = media_asset_queryset_for_user(user, prop).values_list(
        "capture_id", flat=True
    )
    return base_qs.filter(
        Q(id__in=allowed_media_capture_ids)
        | Q(visit__isnull=True, visibility__in=OWNER_VISIBLE_LEVELS)
    ).distinct()


def _authorized_visit_media_ids_from_allowed_visit(visit: Visit) -> set[str]:
    """Résout les UUID MediaAsset autorisés sur une visite déjà vérifiée comme accessible."""
    snapshot = latest_published_snapshot(visit)
    if snapshot is not None:
        return {str(item["id"]) for item in _extract_snapshot_media_items(snapshot)}

    if visit.status == VisitStatus.TO_REVIEW:
        return set()

    # Visite publiée héritée sans snapshot (rétrocompatibilité)
    return {
        str(uid)
        for uid in MediaAsset.objects.filter(
            property=visit.property,
            capture__visit=visit,
            upload_status=MediaUploadStatus.UPLOADED_VERIFIED,
            visibility__in=OWNER_VISIBLE_LEVELS,
        ).values_list("id", flat=True)
    }


def _authorized_visit_media_ids_for_owner(user: User, visit: Visit) -> set[str]:
    """Résout l'ensemble des UUID MediaAsset autorisés pour un propriétaire sur une visite donnée."""
    if not visit_queryset_for_user(user, visit.property).filter(pk=visit.pk).exists():
        return set()
    return _authorized_visit_media_ids_from_allowed_visit(visit)


def media_asset_queryset_for_user(user: User, prop: Property) -> QuerySet[MediaAsset]:
    """
    Filtre strictement les MediaAsset d'une propriété selon le rôle :
    - Admin / Intendant habilité : tous les médias de la propriété.
    - Fournisseur / Non habilité : aucun média.
    - Propriétaire / Occupant :
      * Médias vérifiés (UPLOADED_VERIFIED) autorisés par le dernier VisitPublishedSnapshot
        des visites publiées (isolation complète des brouillons en correction TO_REVIEW).
      * Médias autonomes hors visite vérifiés en OWNER_VISIBLE / CONTRACTOR_SHARED.
    """
    if not user.is_authenticated or not user.is_active:
        return MediaAsset.objects.none()

    base_qs = MediaAsset.objects.select_related(
        "property",
        "capture",
        "capture__visit",
        "capture__inspection_point",
        "uploaded_by",
    ).filter(property=prop)

    if is_artefact_admin(user) or can_view_internal_notes(user, prop):
        return base_qs

    membership = get_membership(user, prop)
    if membership is None or membership.role.code == RoleCode.CONTRACTOR:
        return MediaAsset.objects.none()

    allowed_ids: set[str] = set()
    for visit in visit_queryset_for_user(user, prop):
        allowed_ids.update(_authorized_visit_media_ids_from_allowed_visit(visit))

    return base_qs.filter(
        upload_status=MediaUploadStatus.UPLOADED_VERIFIED,
    ).filter(
        Q(id__in=allowed_ids)
        | Q(capture__visit__isnull=True, visibility__in=OWNER_VISIBLE_LEVELS)
    )


def get_authorized_media_asset_or_403(user: User, media_asset_id: UUID | str) -> MediaAsset:
    """
    Résout un MediaAsset par UUID et vérifie l'autorisation côté serveur (anti-IDOR individuel).
    """
    if not user.is_authenticated or not user.is_active:
        raise PermissionDenied("Authentification requise.")

    asset = get_object_or_404(
        MediaAsset.objects.select_related(
            "property",
            "capture",
            "capture__visit",
            "capture__inspection_point",
            "uploaded_by",
        ),
        pk=media_asset_id,
    )

    if is_artefact_admin(user) or can_view_internal_notes(user, asset.property):
        return asset

    membership = get_membership(user, asset.property)
    if membership is None or membership.role.code == RoleCode.CONTRACTOR:
        raise PermissionDenied("Accès refusé à ce média.")

    if asset.upload_status != MediaUploadStatus.UPLOADED_VERIFIED:
        raise PermissionDenied("Ce média n'est pas disponible à la consultation.")

    if asset.capture.visit_id is not None:
        allowed_ids = _authorized_visit_media_ids_for_owner(user, asset.capture.visit)
        if str(asset.id) not in allowed_ids:
            raise PermissionDenied("Accès refusé à ce média (non publié ou interne).")
        return asset

    if asset.visibility not in OWNER_VISIBLE_LEVELS:
        raise PermissionDenied("Ce média est strictement interne.")
    return asset


def serialize_media_asset_for_user(user: User, media_asset: MediaAsset) -> dict[str, Any]:
    """
    Projection explicite par liste blanche (allow-list) d'un MediaAsset selon le rôle.
    N'expose JAMAIS original_storage_key, storage_backend, dérivés internes ni reference_code.
    Pour un propriétaire/occupant sur une visite publiée avec snapshot, retourne l'entrée figée.
    """
    authorized = get_authorized_media_asset_or_403(user, media_asset.id)
    is_steward = is_artefact_admin(user) or can_view_internal_notes(user, authorized.property)

    if not is_steward and authorized.capture.visit_id is not None:
        snapshot = latest_published_snapshot(authorized.capture.visit)
        if snapshot is not None:
            target_id = str(authorized.id)
            for item in _extract_snapshot_media_items(snapshot):
                if str(item["id"]) == target_id:
                    return _deserialize_snapshot_media_item(item)
            raise PermissionDenied("Ce média n'appartient pas à la version publiée.")

    data: dict[str, Any] = {
        "id": str(authorized.id),
        "capture_id": str(authorized.capture_id),
        "property_id": str(authorized.property_id),
        "visit_id": str(authorized.capture.visit_id) if authorized.capture.visit_id else None,
        "inspection_point_id": (
            str(authorized.capture.inspection_point_id)
            if authorized.capture.inspection_point_id
            else None
        ),
        "inspection_point_code": (
            authorized.capture.inspection_point.code
            if authorized.capture.inspection_point_id
            else None
        ),
        "observation_id": (
            str(authorized.capture.observation_id) if authorized.capture.observation_id else None
        ),
        "media_kind": authorized.media_kind,
        "mime_type": authorized.mime_type,
        "file_size_bytes": authorized.file_size_bytes,
        "sort_order": authorized.sort_order,
        "visibility": authorized.visibility,
        "duration_ms": authorized.duration_ms,
        "width": authorized.width,
        "height": authorized.height,
        "client_captured_at": authorized.client_captured_at,
    }
    if is_steward:
        data["upload_status"] = authorized.upload_status
        data["revision"] = authorized.revision
    return data


def serialize_visit_media_assets_for_user(user: User, visit: Visit) -> list[dict[str, Any]]:
    """
    Retourne la liste ordonnée des médias autorisés d'une visite selon le rôle :
    - Propriétaire / Occupant : lit strictement media_assets_payload du dernier snapshot
      (compatible avec les anciens snapshots sans clé -> []).
    - Intendant / Admin : lit les médias vérifiés courants de la visite.
    """
    if not user.is_authenticated or not user.is_active:
        raise PermissionDenied("Authentification requise.")
    if not visit_queryset_for_user(user, visit.property).filter(pk=visit.pk).exists():
        raise PermissionDenied("Accès refusé à cette visite.")

    is_steward = is_artefact_admin(user) or can_view_internal_notes(user, visit.property)
    if not is_steward:
        snapshot = latest_published_snapshot(visit)
        if snapshot is not None:
            return [_deserialize_snapshot_media_item(item) for item in _extract_snapshot_media_items(snapshot)]
        if visit.status == VisitStatus.TO_REVIEW:
            raise PermissionDenied("Cette visite n'a pas encore de version publiée.")
        legacy_assets = MediaAsset.objects.select_related(
            "property", "capture", "capture__visit", "capture__inspection_point"
        ).filter(
            property=visit.property,
            capture__visit=visit,
            upload_status=MediaUploadStatus.UPLOADED_VERIFIED,
            visibility__in=OWNER_VISIBLE_LEVELS,
        ).order_by("capture__client_captured_at", "sort_order", "created_at", "id")
        return [serialize_media_asset_for_user(user, asset) for asset in legacy_assets]

    steward_assets = MediaAsset.objects.select_related(
        "property", "capture", "capture__visit", "capture__inspection_point"
    ).filter(
        property=visit.property,
        capture__visit=visit,
    ).order_by("capture__client_captured_at", "sort_order", "created_at", "id")
    return [serialize_media_asset_for_user(user, asset) for asset in steward_assets]


def _parse_byte_range(range_header: str, total_size: int) -> tuple[int, int] | None:
    """Parse un en-tête HTTP Range (bytes=start-end / bytes=start- / bytes=-suffix)."""
    match = _RANGE_RE.match((range_header or "").strip())
    if not match or total_size <= 0:
        return None
    start_str, end_str = match.groups()
    if not start_str and not end_str:
        return None

    if start_str == "":
        suffix = int(end_str)
        if suffix <= 0:
            return None
        start = max(total_size - suffix, 0)
        end = total_size - 1
    else:
        start = int(start_str)
        end = int(end_str) if end_str else total_size - 1
        if start >= total_size or start > end:
            return None
        end = min(end, total_size - 1)
    return start, end


def _iter_stream_slice(
    storage: MediaStorageBackend,
    storage_key: str,
    start: int,
    length: int,
) -> Iterator[bytes]:
    stream = storage.open_stream(storage_key)
    try:
        if start > 0:
            stream.seek(start)
        remaining = length
        while remaining > 0:
            chunk = stream.read(min(STREAM_CHUNK_SIZE, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk
    finally:
        stream.close()


def stream_authorized_media_response(
    request: HttpRequest,
    media_asset_id: UUID | str,
    *,
    storage: MediaStorageBackend,
) -> HttpResponse:
    """
    Proxy streaming authentifié par UUID :
    - Vérifie get_authorized_media_asset_or_403 (anti-IDOR + snapshot).
    - Prend en charge HTTP Range (206 Partial Content / 416 Range Not Satisfiable).
    - Pose X-Content-Type-Options: nosniff, Accept-Ranges: bytes et Cache-Control strict.
    """
    asset = get_authorized_media_asset_or_403(request.user, media_asset_id)
    if asset.upload_status != MediaUploadStatus.UPLOADED_VERIFIED:
        raise PermissionDenied("Ce média n'est pas encore vérifié.")

    total_size = storage.size(asset.original_storage_key)
    is_internal_or_draft = asset.visibility == VisibilityLevel.INTERNAL_ONLY or (
        asset.capture.visit_id is not None
        and asset.capture.visit.status not in {VisitStatus.VALIDATED_SHARED, VisitStatus.ARCHIVED}
    )
    cache_control = "private, no-store" if is_internal_or_draft else "private, max-age=300"

    range_header = request.META.get("HTTP_RANGE", "")
    if range_header:
        parsed = _parse_byte_range(range_header, total_size)
        if parsed is None:
            resp_416 = HttpResponse(status=416)
            resp_416["Content-Range"] = f"bytes */{total_size}"
            resp_416["X-Content-Type-Options"] = "nosniff"
            resp_416["Cache-Control"] = cache_control
            return resp_416

        start, end = parsed
        content_length = end - start + 1
        response = StreamingHttpResponse(
            _iter_stream_slice(storage, asset.original_storage_key, start, content_length),
            status=206,
            content_type=asset.mime_type,
        )
        response["Content-Range"] = f"bytes {start}-{end}/{total_size}"
        response["Content-Length"] = str(content_length)
    else:
        response = StreamingHttpResponse(
            _iter_stream_slice(storage, asset.original_storage_key, 0, total_size),
            status=200,
            content_type=asset.mime_type,
        )
        response["Content-Length"] = str(total_size)

    response["Accept-Ranges"] = "bytes"
    response["X-Content-Type-Options"] = "nosniff"
    response["Content-Disposition"] = "inline"
    response["Cache-Control"] = cache_control
    return response
