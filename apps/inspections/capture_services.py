"""
Services métier de capture terrain multimédia — Sous-cycle 3.3A.

Garanties :
- RBAC strict côté serveur (PERM_CONDUCT_VISIT pour capture/dépôt/contextualisation/visibilité,
  PERM_VALIDATE_VISIT pour suppression contrôlée).
- Défaut strict INTERNAL_ONLY (jamais d'exposition propriétaire implicite).
- Validation liste blanche MIME + signatures binaires (magic bytes) avant écriture disque.
- Staging -> vérification SHA-256 -> promotion atomique -> transaction DB + ActivityLog
  avec compensation physique immédiate en cas d'échec DB ou ActivityLog (zéro orphelin).
- Suppression contrôlée et journalisée (références snapshots, politique de rétention,
  ActivityLog atomique, suppression physique uniquement après succès transactionnel).
"""

import hashlib
import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection, transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.accounts.policies import (
    PERM_CONDUCT_VISIT,
    PERM_VALIDATE_VISIT,
    has_property_permission,
)
from apps.core.models import VisibilityLevel
from apps.inspections.media_storage import MediaStorageBackend
from apps.inspections.models import (
    Capture,
    CaptureKind,
    CaptureStatus,
    InspectionPoint,
    MediaAsset,
    MediaKind,
    MediaUploadStatus,
    Observation,
    SyncConflictError,
    SyncEntityType,
    Visit,
    VisitPublishedSnapshot,
    VisitStatus,
)
from apps.properties.models import Building, Component, Equipment, Property, Space
from apps.timeline.models import ActivityEventType
from apps.timeline.services import record_activity

_LOCKED_VISIT_STATUSES = frozenset({VisitStatus.VALIDATED_SHARED, VisitStatus.ARCHIVED})
_UNSET = object()

MAX_FILE_SIZE_BY_MEDIA_KIND: dict[str, int] = {
    MediaKind.PHOTO: 25 * 1024 * 1024,  # 25 Mio
    MediaKind.AUDIO: 50 * 1024 * 1024,  # 50 Mio
    MediaKind.VIDEO: 150 * 1024 * 1024,  # 150 Mio
}

ALLOWED_MIME_EXTENSIONS_BY_KIND: dict[str, dict[str, str]] = {
    MediaKind.PHOTO: {
        "image/jpeg": ".jpg",
        "image/png": ".png",
        "image/webp": ".webp",
        "image/heic": ".heic",
        "image/heif": ".heif",
    },
    MediaKind.AUDIO: {
        "audio/webm": ".webm",
        "audio/ogg": ".ogg",
        "audio/mp4": ".m4a",
        "audio/m4a": ".m4a",
        "audio/mpeg": ".mp3",
        "audio/wav": ".wav",
    },
    MediaKind.VIDEO: {
        "video/mp4": ".mp4",
        "video/webm": ".webm",
        "video/quicktime": ".mov",
    },
}

_MEDIA_KIND_TO_SYNC_ENTITY: dict[str, str] = {
    MediaKind.PHOTO: SyncEntityType.MEDIA_PHOTO,
    MediaKind.AUDIO: SyncEntityType.MEDIA_AUDIO,
    MediaKind.VIDEO: SyncEntityType.MEDIA_VIDEO,
}

_SAFE_SEGMENT_RE = re.compile(r"[^A-Za-z0-9._-]+")


def _require_conduct_visit_permission(actor: User, prop: Property) -> None:
    if not has_property_permission(actor, prop, PERM_CONDUCT_VISIT):
        raise PermissionDenied("Action réservée aux intendants habilités à mener une visite.")


def _require_validate_visit_permission(actor: User, prop: Property) -> None:
    if not has_property_permission(actor, prop, PERM_VALIDATE_VISIT):
        raise PermissionDenied("Action réservée aux utilisateurs habilités à valider ou gouverner les médias.")


def _sanitize_path_segment(raw: str, fallback: str) -> str:
    cleaned = _SAFE_SEGMENT_RE.sub("_", (raw or "").strip()).strip("._-")
    return cleaned[:64] if cleaned else fallback


def _sanitize_original_filename(raw_filename: str, fallback_ext: str) -> str:
    base = Path((raw_filename or "").replace("\\", "/")).name.strip()
    cleaned = re.sub(r"[\x00-\x1f\x7f]+", "", base)
    if not cleaned or cleaned in {".", ".."}:
        return f"media{fallback_ext}"
    return cleaned[:255]


def _matches_magic_bytes(mime_type: str, data: bytes) -> bool:
    """Vérifie la signature binaire réelle (magic bytes) correspondant au MIME déclaré."""
    if mime_type == "image/jpeg":
        return len(data) >= 3 and data[:3] == b"\xff\xd8\xff"
    if mime_type == "image/png":
        return len(data) >= 8 and data[:8] == b"\x89PNG\r\n\x1a\n"
    if mime_type == "image/webp":
        return len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    if mime_type in {"image/heic", "image/heif"}:
        return (
            len(data) >= 12
            and data[4:8] == b"ftyp"
            and data[8:12] in {b"heic", b"heix", b"hevc", b"hevx", b"mif1", b"msf1"}
        )
    if mime_type in {"audio/webm", "video/webm"}:
        return len(data) >= 4 and data[:4] == b"\x1a\x45\xdf\xa3"
    if mime_type == "audio/ogg":
        return len(data) >= 4 and data[:4] == b"OggS"
    if mime_type == "audio/wav":
        return len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WAVE"
    if mime_type == "audio/mpeg":
        return (len(data) >= 3 and data[:3] == b"ID3") or (
            len(data) >= 2 and data[0] == 0xFF and (data[1] & 0xE0) == 0xE0
        )
    if mime_type in {"video/mp4", "audio/mp4", "audio/m4a", "video/quicktime"}:
        return len(data) >= 12 and data[4:8] == b"ftyp"
    return False


def _validate_media_metadata(
    *,
    media_kind: str,
    mime_type: str,
    file_size_bytes: int,
) -> tuple[str, str]:
    """
    Valide media_kind, taille positive et bornée, et liste blanche MIME (réutilisé par 3.3A et 3.3B).
    Retourne (normalized_mime, safe_extension).
    """
    if media_kind not in ALLOWED_MIME_EXTENSIONS_BY_KIND:
        raise ValidationError({"media_kind": f"Type de média non pris en charge : {media_kind!r}."})

    if not isinstance(file_size_bytes, int) or isinstance(file_size_bytes, bool) or file_size_bytes <= 0:
        raise ValidationError({"file_size_bytes": "Le fichier média ne peut pas être vide."})

    max_size = MAX_FILE_SIZE_BY_MEDIA_KIND[media_kind]
    if file_size_bytes > max_size:
        raise ValidationError(
            {
                "file_size_bytes": (
                    f"Taille maximale dépassée pour {media_kind} "
                    f"({file_size_bytes} > {max_size} octets)."
                )
            }
        )

    normalized_mime = (mime_type or "").split(";", 1)[0].strip().lower()
    allowed_mimes = ALLOWED_MIME_EXTENSIONS_BY_KIND[media_kind]
    if normalized_mime not in allowed_mimes:
        raise ValidationError(
            {"mime_type": f"Type MIME interdit ou incompatible avec {media_kind} : {normalized_mime!r}."}
        )

    return normalized_mime, allowed_mimes[normalized_mime]


def _validate_media_payload(
    *,
    media_kind: str,
    mime_type: str,
    content_bytes: bytes,
) -> tuple[str, str]:
    """
    Valide media_kind, taille non nulle et bornée, liste blanche MIME et magic bytes.
    Retourne (normalized_mime, safe_extension).
    """
    if not isinstance(content_bytes, (bytes, bytearray)) or len(content_bytes) == 0:
        raise ValidationError({"content_bytes": "Le fichier média ne peut pas être vide."})

    raw_bytes = bytes(content_bytes)
    normalized_mime, safe_ext = _validate_media_metadata(
        media_kind=media_kind,
        mime_type=mime_type,
        file_size_bytes=len(raw_bytes),
    )

    if not _matches_magic_bytes(normalized_mime, raw_bytes):
        raise ValidationError(
            {
                "content_bytes": (
                    f"Signature binaire (magic bytes) invalide pour le type MIME {normalized_mime}."
                )
            }
        )

    return normalized_mime, safe_ext


def _derive_capture_status(capture: Capture) -> str:
    if capture.observation_id is not None:
        return CaptureStatus.LINKED
    if any(
        field_id is not None
        for field_id in (
            capture.building_id,
            capture.space_id,
            capture.component_id,
            capture.equipment_id,
            capture.inspection_point_id,
        )
    ):
        return CaptureStatus.CONTEXTUALIZED
    return CaptureStatus.OPEN


def _build_original_storage_key(capture: Capture, media_id: UUID, safe_ext: str) -> str:
    prop_segment = _sanitize_path_segment(capture.property.reference_code, str(capture.property_id))
    scope_segment = (
        _sanitize_path_segment(capture.visit.visit_code, str(capture.visit_id))
        if capture.visit_id is not None
        else "standalone"
    )
    return f"{prop_segment}/interne-artefact/captures/{scope_segment}/originals/{media_id}{safe_ext}"


def _is_media_referenced_in_any_snapshot(property_id: UUID, media_asset_id: UUID) -> bool:
    """
    Vérifie si media_asset_id figure dans un VisitPublishedSnapshot de la même propriété,
    indépendamment du visit_id courant de la Capture (résiste au détachement ou déplacement
    de capture tout en restant strictement cloisonné par property_id).
    """
    target_id = str(media_asset_id)
    for visit_payload in VisitPublishedSnapshot.objects.filter(
        visit__property_id=property_id
    ).values_list("visit_payload", flat=True):
        if not isinstance(visit_payload, dict):
            continue
        media_items = visit_payload.get("media_assets_payload") or []
        if any(isinstance(item, dict) and item.get("id") == target_id for item in media_items):
            return True
    return False


@transaction.atomic
def create_capture(
    *,
    actor: User,
    prop: Property,
    capture_kind: str = CaptureKind.PHOTO,
    visit: Visit | None = None,
    building: Building | None = None,
    space: Space | None = None,
    component: Component | None = None,
    equipment: Equipment | None = None,
    inspection_point: InspectionPoint | None = None,
    observation: Observation | None = None,
    raw_text: str = "",
    visibility: str = VisibilityLevel.INTERNAL_ONLY,
    client_captured_at: datetime | None = None,
    client_sync_id: UUID | None = None,
) -> Capture:
    """
    Crée une Capture terrain (défaut strict INTERNAL_ONLY) avec contrôle RBAC,
    verrouillage de visite (Option B) et journalisation atomique ActivityLog (INTERNAL_ONLY).
    """
    _require_conduct_visit_permission(actor, prop)
    if visibility not in VisibilityLevel.values:
        raise ValidationError({"visibility": f"Visibilité invalide : {visibility!r}."})
    if capture_kind not in CaptureKind.values:
        raise ValidationError({"capture_kind": f"Type de capture invalide : {capture_kind!r}."})

    locked_visit = None
    if visit is not None:
        locked_visit = Visit.objects.select_for_update(of=("self",)).get(pk=visit.pk)
        if locked_visit.status in _LOCKED_VISIT_STATUSES:
            raise ValidationError(
                "Impossible de créer une capture sur une visite validée ou archivée."
            )

    capture = Capture(
        property=prop,
        visit=locked_visit,
        building=building,
        space=space,
        component=component,
        equipment=equipment,
        inspection_point=inspection_point,
        observation=observation,
        captured_by=actor,
        capture_kind=capture_kind,
        raw_text=raw_text or "",
        visibility=visibility,
        client_captured_at=client_captured_at or timezone.now(),
        client_sync_id=client_sync_id,
    )
    capture.status = _derive_capture_status(capture)
    capture.full_clean()
    capture.save()

    record_activity(
        prop=prop,
        actor=actor,
        event_type=ActivityEventType.CAPTURE_RECORDED,
        target_object=capture,
        summary=f"Capture terrain enregistrée ({capture.capture_kind}, statut {capture.status}).",
        visibility=VisibilityLevel.INTERNAL_ONLY,
        payload={
            "capture_kind": capture.capture_kind,
            "status": capture.status,
            "visit_id": str(capture.visit_id) if capture.visit_id else None,
            "inspection_point_code": (
                capture.inspection_point.code if capture.inspection_point_id else None
            ),
            "observation_id": str(capture.observation_id) if capture.observation_id else None,
            "revision": capture.revision,
        },
    )
    return capture


@transaction.atomic
def link_capture_context(
    *,
    actor: User,
    capture: Capture,
    expected_revision: int,
    building: Any = _UNSET,
    space: Any = _UNSET,
    component: Any = _UNSET,
    equipment: Any = _UNSET,
    inspection_point: Any = _UNSET,
    observation: Any = _UNSET,
) -> Capture:
    """
    Rattache ou met à jour le contexte patrimonial/inspection d'une Capture existante.
    Applique un verrouillage anti-deadlock (Visit puis Capture), le contrôle optimiste
    expected_revision et la journalisation atomique ActivityLog (INTERNAL_ONLY).
    """
    _require_conduct_visit_permission(actor, capture.property)
    if not isinstance(expected_revision, int) or expected_revision < 1:
        raise ValidationError("expected_revision doit être un entier supérieur ou égal à 1.")

    visit_id = Capture.objects.filter(pk=capture.pk).values_list("visit_id", flat=True).first()
    locked_visit = None
    if visit_id is not None:
        locked_visit = Visit.objects.select_for_update(of=("self",)).get(pk=visit_id)

    locked = (
        Capture.objects.select_for_update(of=("self",))
        .select_related("property", "visit", "inspection_point")
        .get(pk=capture.pk)
    )
    if locked_visit is not None and locked_visit.status in _LOCKED_VISIT_STATUSES:
        raise ValidationError(
            "Impossible de modifier le contexte d'une capture sur une visite validée ou archivée."
        )
    if locked.revision != expected_revision:
        raise SyncConflictError(
            f"Conflit de révision sur la capture {locked.id} "
            f"(attendue : {expected_revision}, serveur : {locked.revision}).",
            code="REVISION_CONFLICT",
            entity_type="CAPTURE",
            entity_id=str(locked.id),
            client_sync_id=locked.client_sync_id,
            expected_revision=expected_revision,
            current_revision=locked.revision,
            server_state={
                "status": locked.status,
                "revision": locked.revision,
                "inspection_point_id": (
                    str(locked.inspection_point_id) if locked.inspection_point_id else None
                ),
                "observation_id": str(locked.observation_id) if locked.observation_id else None,
            },
        )

    updated_fields: list[str] = []
    for field_name, value in (
        ("building", building),
        ("space", space),
        ("component", component),
        ("equipment", equipment),
        ("inspection_point", inspection_point),
        ("observation", observation),
    ):
        if value is not _UNSET:
            setattr(locked, field_name, value)
            updated_fields.append(field_name)

    locked.status = _derive_capture_status(locked)
    locked.revision += 1
    locked.full_clean()
    locked.save()

    record_activity(
        prop=locked.property,
        actor=actor,
        event_type=ActivityEventType.CAPTURE_CONTEXTUALIZED,
        target_object=locked,
        summary=f"Contexte de capture mis à jour (statut {locked.status}, rév. {locked.revision}).",
        visibility=VisibilityLevel.INTERNAL_ONLY,
        payload={
            "status": locked.status,
            "visit_id": str(locked.visit_id) if locked.visit_id else None,
            "inspection_point_code": (
                locked.inspection_point.code if locked.inspection_point_id else None
            ),
            "observation_id": str(locked.observation_id) if locked.observation_id else None,
            "updated_fields": sorted(updated_fields),
            "revision": locked.revision,
        },
    )
    return locked


def store_media_asset(
    *,
    actor: User,
    capture: Capture,
    media_kind: str,
    original_filename: str,
    mime_type: str,
    content_bytes: bytes,
    storage: MediaStorageBackend,
    visibility: str = VisibilityLevel.INTERNAL_ONLY,
    client_captured_at: datetime | None = None,
    client_sync_id: UUID | None = None,
    sort_order: int = 0,
    retention_until: datetime | None = None,
) -> MediaAsset:
    """
    Valide, dépose en zone staging, promeut atomiquement hors PostgreSQL puis crée MediaAsset
    et son ActivityLog (INTERNAL_ONLY) dans une transaction atomique avec compensation physique
    en cas d'échec (zéro fichier orphelin, zéro ligne partielle).
    """
    if capture is None:
        raise ValidationError({"capture": "Une capture valide est obligatoire pour déposer un média."})

    _require_conduct_visit_permission(actor, capture.property)

    if visibility not in VisibilityLevel.values:
        raise ValidationError({"visibility": f"Visibilité invalide : {visibility!r}."})
    if sort_order < 0:
        raise ValidationError({"sort_order": "sort_order doit être positif ou nul."})

    # Pré-vérification avant toute écriture disque (évite tout staging inutile sur visite verrouillée)
    if capture.visit_id is not None:
        visit_status = Visit.objects.filter(pk=capture.visit_id).values_list("status", flat=True).first()
        if visit_status in _LOCKED_VISIT_STATUSES:
            raise ValidationError(
                "Impossible d'ajouter un média sur une visite validée ou archivée."
            )

    normalized_mime, safe_ext = _validate_media_payload(
        media_kind=media_kind,
        mime_type=mime_type,
        content_bytes=content_bytes,
    )
    raw_bytes = bytes(content_bytes)
    expected_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    safe_filename = _sanitize_original_filename(original_filename, safe_ext)

    media_id = uuid.uuid4()
    staging_key = f"{media_id}.part"
    final_storage_key = _build_original_storage_key(capture, media_id, safe_ext)

    # Phase 1 : Staging + vérification SHA-256 réel + promotion atomique sur le stockage externe
    promoted = False
    try:
        staged_info = storage.stage_bytes(staging_key, raw_bytes)
        if staged_info.sha256 != expected_sha256 or staged_info.file_size_bytes != len(raw_bytes):
            raise ValidationError(
                "Échec de vérification d'intégrité SHA-256 lors du staging du média."
            )
        final_info = storage.promote_staged(staging_key, final_storage_key)
        promoted = True
        if final_info.sha256 != expected_sha256 or final_info.file_size_bytes != len(raw_bytes):
            raise ValidationError(
                "Échec de vérification d'intégrité SHA-256 après promotion du média."
            )
    except BaseException:
        try:
            storage.cleanup_staged(staging_key)
        except Exception:
            pass
        if promoted:
            try:
                storage.delete_key(final_storage_key)
            except Exception:
                pass
        raise

    # Phase 2 : Persistance atomique MediaAsset + ActivityLog avec compensation physique si rollback
    try:
        with transaction.atomic():
            locked_visit = None
            if capture.visit_id is not None:
                locked_visit = Visit.objects.select_for_update(of=("self",)).get(pk=capture.visit_id)
            locked_capture = (
                Capture.objects.select_for_update(of=("self",))
                .select_related("property", "visit")
                .get(pk=capture.pk)
            )
            if locked_visit is not None and locked_visit.status in _LOCKED_VISIT_STATUSES:
                raise ValidationError(
                    "Impossible d'ajouter un média sur une visite validée ou archivée."
                )

            asset = MediaAsset(
                id=media_id,
                property=locked_capture.property,
                capture=locked_capture,
                uploaded_by=actor,
                media_kind=media_kind,
                upload_status=MediaUploadStatus.UPLOADED_VERIFIED,
                visibility=visibility,
                sort_order=sort_order,
                original_filename=safe_filename,
                mime_type=normalized_mime,
                file_size_bytes=final_info.file_size_bytes,
                sha256=final_info.sha256,
                storage_backend=final_info.storage_backend,
                original_storage_key=final_info.storage_key,
                retention_until=retention_until,
                client_captured_at=client_captured_at or timezone.now(),
                client_sync_id=client_sync_id,
            )
            asset.full_clean()
            asset.save()

            record_activity(
                prop=locked_capture.property,
                actor=actor,
                event_type=ActivityEventType.MEDIA_UPLOADED,
                target_object=asset,
                summary=f"Média vérifié et archivé ({asset.media_kind}, {asset.file_size_bytes} octets).",
                visibility=VisibilityLevel.INTERNAL_ONLY,
                payload={
                    "capture_id": str(locked_capture.id),
                    "visit_id": str(locked_capture.visit_id) if locked_capture.visit_id else None,
                    "media_kind": asset.media_kind,
                    "mime_type": asset.mime_type,
                    "file_size_bytes": asset.file_size_bytes,
                    "sha256": asset.sha256,
                    "visibility": asset.visibility,
                    "revision": asset.revision,
                },
            )
            return asset
    except BaseException:
        # Compensation physique : supprimer immédiatement le fichier promu pour éviter tout orphelin
        try:
            storage.delete_key(final_storage_key)
        except Exception:
            pass
        try:
            storage.cleanup_staged(staging_key)
        except Exception:
            pass
        raise


@transaction.atomic
def set_media_asset_visibility(
    *,
    actor: User,
    media_asset: MediaAsset,
    expected_revision: int,
    visibility: str,
) -> MediaAsset:
    """
    Changement explicite (opt-in / révocation) de la visibilité d'un MediaAsset.
    Exige PERM_CONDUCT_VISIT, expected_revision et une visite non verrouillée.
    """
    _require_conduct_visit_permission(actor, media_asset.property)
    if not isinstance(expected_revision, int) or expected_revision < 1:
        raise ValidationError("expected_revision doit être un entier supérieur ou égal à 1.")
    if visibility not in VisibilityLevel.values:
        raise ValidationError({"visibility": f"Visibilité invalide : {visibility!r}."})

    visit_id = (
        MediaAsset.objects.filter(pk=media_asset.pk)
        .values_list("capture__visit_id", flat=True)
        .first()
    )
    locked_visit = None
    if visit_id is not None:
        locked_visit = Visit.objects.select_for_update(of=("self",)).get(pk=visit_id)

    locked = (
        MediaAsset.objects.select_for_update(of=("self",))
        .select_related("property", "capture", "capture__visit")
        .get(pk=media_asset.pk)
    )
    if locked_visit is not None and locked_visit.status in _LOCKED_VISIT_STATUSES:
        raise ValidationError(
            "Impossible de modifier la visibilité d'un média sur une visite validée ou archivée."
        )
    if locked.revision != expected_revision:
        raise SyncConflictError(
            f"Conflit de révision sur le média {locked.id} "
            f"(attendue : {expected_revision}, serveur : {locked.revision}).",
            code="REVISION_CONFLICT",
            entity_type=_MEDIA_KIND_TO_SYNC_ENTITY.get(locked.media_kind, "MEDIA"),
            entity_id=str(locked.id),
            client_sync_id=locked.client_sync_id,
            expected_revision=expected_revision,
            current_revision=locked.revision,
            server_state={
                "visibility": locked.visibility,
                "revision": locked.revision,
            },
        )

    previous_visibility = locked.visibility
    locked.visibility = visibility
    locked.revision += 1
    locked.full_clean()
    locked.save()

    record_activity(
        prop=locked.property,
        actor=actor,
        event_type=ActivityEventType.MEDIA_VISIBILITY_CHANGED,
        target_object=locked,
        summary=(
            f"Visibilité du média {locked.media_kind} modifiée "
            f"({previous_visibility} -> {locked.visibility}, rév. {locked.revision})."
        ),
        visibility=VisibilityLevel.INTERNAL_ONLY,
        payload={
            "capture_id": str(locked.capture_id),
            "visit_id": str(locked.capture.visit_id) if locked.capture.visit_id else None,
            "media_kind": locked.media_kind,
            "from_visibility": previous_visibility,
            "to_visibility": locked.visibility,
            "revision": locked.revision,
        },
    )
    return locked


def delete_media_asset(
    *,
    actor: User,
    media_asset: MediaAsset,
    expected_revision: int,
    reason: str,
    storage: MediaStorageBackend,
) -> dict[str, Any]:
    """
    Service métier contrôlé de suppression d'un MediaAsset :
    - Exige PERM_VALIDATE_VISIT, un motif non vide et expected_revision.
    - Bloque toute suppression sur visite verrouillée (VALIDATED_SHARED / ARCHIVED).
    - Bloque toute suppression d'un média référencé par un VisitPublishedSnapshot immuable.
    - Respecte la politique de rétention minimale (retention_until).
    - Journalise MEDIA_DELETED (INTERNAL_ONLY, sans exposer de chemin interne), positionne le
      contexte transactionnel local `artec.controlled_media_delete_id` (réinitialisé dans finally),
      puis exécute la suppression DB validée par le trigger PostgreSQL BEFORE DELETE ; la
      suppression des fichiers physiques est programmée via `transaction.on_commit()` afin de ne
      jamais s'exécuter avant le commit effectif de la transaction PostgreSQL (y compris en cas
      de transaction englobante externe faisant rollback).
    - Risque résiduel documenté : si un échec I/O survient dans le callback `on_commit` après
      le commit DB, la ligne DB reste supprimée et le fichier physique devient un orphelin inerte
      non récupéré automatiquement (réconciliation périodique ultérieure requise).
    - Limite de sécurité Niveau 1 : `set_config(..., true)` (SET LOCAL) n'est pas une preuve
      d'identité contre un rôle SQL privilégié ; le cloisonnement des rôles PostgreSQL (Niveau 2)
      est requis avant déploiement staging/production.
    """
    _require_validate_visit_permission(actor, media_asset.property)
    clean_reason = (reason or "").strip()
    if not clean_reason:
        raise ValidationError({"reason": "Un motif explicite est obligatoire pour supprimer un média."})
    if not isinstance(expected_revision, int) or expected_revision < 1:
        raise ValidationError("expected_revision doit être un entier supérieur ou égal à 1.")

    keys_to_delete: list[str] = []
    deleted_media_id = media_asset.id

    with transaction.atomic():
        visit_id = (
            MediaAsset.objects.filter(pk=media_asset.pk)
            .values_list("capture__visit_id", flat=True)
            .first()
        )
        locked_visit = None
        if visit_id is not None:
            locked_visit = Visit.objects.select_for_update(of=("self",)).get(pk=visit_id)

        locked = (
            MediaAsset.objects.select_for_update(of=("self",))
            .select_related("property", "capture", "capture__visit")
            .get(pk=media_asset.pk)
        )
        if locked_visit is not None and locked_visit.status in _LOCKED_VISIT_STATUSES:
            raise ValidationError(
                "Impossible de supprimer un média rattaché à une visite validée ou archivée."
            )
        if locked.revision != expected_revision:
            raise SyncConflictError(
                f"Conflit de révision lors de la suppression du média {locked.id} "
                f"(attendue : {expected_revision}, serveur : {locked.revision}).",
                code="REVISION_CONFLICT",
                entity_type=_MEDIA_KIND_TO_SYNC_ENTITY.get(locked.media_kind, "MEDIA"),
                entity_id=str(locked.id),
                client_sync_id=locked.client_sync_id,
                expected_revision=expected_revision,
                current_revision=locked.revision,
                server_state={"revision": locked.revision, "visibility": locked.visibility},
            )
        if _is_media_referenced_in_any_snapshot(locked.property_id, locked.id):
            raise ValidationError(
                "Impossible de supprimer un média référencé dans un snapshot de visite publié."
            )
        if locked.retention_until is not None and timezone.now() < locked.retention_until:
            raise ValidationError(
                "Impossible de supprimer un média avant l'expiration de sa politique de rétention."
            )

        keys_to_delete = [
            key
            for key in (
                locked.original_storage_key,
                locked.thumbnail_storage_key,
                locked.optimized_storage_key,
            )
            if key
        ]
        deleted_media_id = locked.id

        record_activity(
            prop=locked.property,
            actor=actor,
            event_type=ActivityEventType.MEDIA_DELETED,
            target_object=locked,
            summary=f"Média {locked.media_kind} supprimé par service contrôlé (rév. {locked.revision}).",
            visibility=VisibilityLevel.INTERNAL_ONLY,
            payload={
                "capture_id": str(locked.capture_id),
                "visit_id": str(locked.capture.visit_id) if locked.capture.visit_id else None,
                "media_kind": locked.media_kind,
                "file_size_bytes": locked.file_size_bytes,
                "sha256": locked.sha256,
                "deleted_revision": locked.revision,
                "reason": clean_reason,
            },
        )
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT set_config('artec.controlled_media_delete_id', %s, true)",
                [str(locked.id)],
            )
        try:
            locked._delete_from_controlled_service()
        finally:
            if not connection.needs_rollback:
                with connection.cursor() as cursor:
                    cursor.execute(
                        "SELECT set_config('artec.controlled_media_delete_id', '', true)"
                    )

        scheduled_keys = tuple(keys_to_delete)

        def _delete_physical_files() -> None:
            for key in scheduled_keys:
                storage.delete_key(key)

        transaction.on_commit(_delete_physical_files)

    return {
        "deleted_media_asset_id": str(deleted_media_id),
        "deleted_files_count": len(keys_to_delete),
        "reason": clean_reason,
    }


def get_capture_media_assets(capture: Capture) -> list[MediaAsset]:
    """Retourne les MediaAsset d'une Capture dans l'ordre exact (sort_order, created_at, id)."""
    return list(
        MediaAsset.objects.select_related("property", "capture", "uploaded_by")
        .filter(capture=capture)
        .order_by("sort_order", "created_at", "id")
    )
