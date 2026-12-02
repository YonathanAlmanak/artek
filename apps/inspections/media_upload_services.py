"""
Services métier de téléversement binaire résumable et synchronisation multimédia — Sous-cycle 3.3B.

Protocole idempotent en 3 phases :
1. init_media_upload()     : RBAC, validation MIME/taille (3.3A), CLOCK_SKEW (3.2C), association
                             par capture ou capture_client_sync_id, reprise exacte si session active
                             (avec réconciliation disque), ou replay idempotent si déjà vérifié.
2. upload_media_chunk()    : écriture par blocs avec fsync, vérification offset exact (rejeu bloc
                             identique idempotent, gap -> CHUNK_OFFSET_CONFLICT), checksum bloc
                             optionnel, garde expiration & verrouillage de visite.
3. finalize_media_upload() : vérification taille + SHA-256 en streaming + magic bytes (3.3A),
                             promotion atomique vers la clé immuable, transaction DB atomique
                             (MediaAsset=UPLOADED_VERIFIED + MediaUploadSession=COMPLETED +
                             SyncOperationReceipt + ActivityLog) avec compensation physique si échec.

Zéro duplication : réutilise les validateurs, clés de stockage et règles de capture_services.py,
sync.py et media_storage.py.
"""

import hashlib
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone

from apps.accounts.models import User
from apps.core.models import VisibilityLevel
from apps.inspections.capture_services import (
    _LOCKED_VISIT_STATUSES,
    _MEDIA_KIND_TO_SYNC_ENTITY,
    _build_original_storage_key,
    _matches_magic_bytes,
    _require_conduct_visit_permission,
    _sanitize_original_filename,
    _validate_media_metadata,
)
from apps.inspections.media_storage import MediaStorageBackend, MediaStorageError
from apps.inspections.models import (
    ALLOWED_SYNC_RECEIPT_METADATA_KEYS,
    Capture,
    MediaAsset,
    MediaUploadSession,
    MediaUploadSessionStatus,
    MediaUploadStatus,
    SyncConflictError,
    SyncEntityType,
    SyncOperationReceipt,
    SyncOperationType,
    Visit,
)
from apps.inspections.sync import (
    SyncOutcome,
    SyncResult,
    _build_client_sync_replay_result,
    _record_sync_receipt,
    _resolve_existing_operation_receipt,
    _validate_client_timestamp,
    compute_canonical_payload_sha256,
)
from apps.properties.models import Property
from apps.timeline.models import ActivityEventType
from apps.timeline.services import record_activity

_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
_ACTIVE_SESSION_STATUSES = frozenset(
    {MediaUploadSessionStatus.INITIATED, MediaUploadSessionStatus.UPLOADING}
)
MAGIC_BYTES_HEAD_LENGTH = 64


class MediaUploadError(ValidationError):
    """Erreur métier structurée du protocole de téléversement résumable (sous-classe ValidationError)."""

    def __init__(self, message: str, *, code: str, details: dict[str, Any] | None = None):
        super().__init__(message, code=code)
        self.error_code = code
        self.details = details or {}


@dataclass(frozen=True)
class MediaUploadInitResult:
    status: SyncOutcome
    session: MediaUploadSession | None
    media_asset: MediaAsset
    capture: Capture
    expected_offset: int
    chunk_size_bytes: int
    resumed: bool
    already_verified: bool


@dataclass(frozen=True)
class MediaUploadChunkResult:
    session: MediaUploadSession
    bytes_received: int
    expected_size_bytes: int
    remaining_bytes: int
    is_complete: bool
    duplicate_chunk: bool


def _normalize_sha256(raw_sha256: str, *, field_name: str = "expected_sha256") -> str:
    cleaned = (raw_sha256 or "").strip().lower()
    if not _SHA256_HEX_RE.match(cleaned):
        raise MediaUploadError(
            f"{field_name} doit être une empreinte SHA-256 hexadécimale de 64 caractères.",
            code="INVALID_SHA256",
        )
    return cleaned


def _resolve_chunk_size(requested: int | None) -> int:
    default_size = int(getattr(settings, "ARTEC_MEDIA_UPLOAD_CHUNK_SIZE_BYTES", 1024 * 1024))
    max_size = int(getattr(settings, "ARTEC_MEDIA_UPLOAD_MAX_CHUNK_SIZE_BYTES", 2 * 1024 * 1024))
    size = default_size if requested is None else requested
    if not isinstance(size, int) or isinstance(size, bool) or size <= 0 or size > max_size:
        raise MediaUploadError(
            f"chunk_size_bytes doit être compris entre 1 et {max_size} octets.",
            code="INVALID_CHUNK_SIZE",
        )
    return size


def _resolve_session_ttl(requested: int | None) -> timedelta:
    default_ttl = int(getattr(settings, "ARTEC_MEDIA_UPLOAD_SESSION_TTL_SECONDS", 24 * 3600))
    ttl = default_ttl if requested is None else requested
    if not isinstance(ttl, int) or isinstance(ttl, bool) or ttl <= 0:
        raise MediaUploadError(
            "session_ttl_seconds doit être un entier strictement positif.",
            code="INVALID_TTL",
        )
    return timedelta(seconds=ttl)


def _entity_type_for_media_kind(media_kind: str) -> SyncEntityType:
    return SyncEntityType(_MEDIA_KIND_TO_SYNC_ENTITY[media_kind])


def _canonical_finalize_payload_sha256(
    *,
    session: MediaUploadSession,
    asset: MediaAsset,
) -> str:
    return compute_canonical_payload_sha256(
        {
            "session_id": str(session.id),
            "media_asset_id": str(asset.id),
            "capture_id": str(asset.capture_id),
            "client_sync_id": str(asset.client_sync_id) if asset.client_sync_id else None,
            "media_kind": asset.media_kind,
            "mime_type": asset.mime_type,
            "file_size_bytes": session.expected_size_bytes,
            "expected_sha256": session.expected_sha256,
        }
    )


def _sanitize_receipt_metadata(raw_metadata: dict[str, Any] | None) -> dict[str, Any]:
    if not raw_metadata:
        return {}
    if not isinstance(raw_metadata, dict):
        raise MediaUploadError("metadata doit être un dictionnaire JSON.", code="INVALID_METADATA")
    disallowed = set(raw_metadata.keys()) - ALLOWED_SYNC_RECEIPT_METADATA_KEYS
    if disallowed:
        raise MediaUploadError(
            f"Clés metadata interdites : {', '.join(sorted(disallowed))}.",
            code="INVALID_METADATA",
        )
    return dict(raw_metadata)


def _resolve_and_lock_capture(
    *,
    prop: Property,
    capture: Capture | None,
    capture_client_sync_id: UUID | None,
) -> tuple[Capture, Visit | None]:
    """
    Résout la Capture cible par objet direct ou par capture_client_sync_id (association hors ligne),
    vérifie l'appartenance stricte à prop (anti-IDOR) et verrouille Visit puis Capture.
    """
    if capture is None and capture_client_sync_id is None:
        raise MediaUploadError(
            "Une capture ou un capture_client_sync_id est obligatoire.",
            code="CAPTURE_REQUIRED",
        )

    if capture is not None:
        if capture.property_id != prop.id:
            raise PermissionDenied("La capture demandée n'appartient pas à cette propriété.")
        target_capture_id = capture.pk
        if capture_client_sync_id is not None and capture.client_sync_id != capture_client_sync_id:
            raise MediaUploadError(
                "capture_id et capture_client_sync_id ne correspondent pas.",
                code="CAPTURE_MISMATCH",
            )
    else:
        resolved = (
            Capture.objects.filter(client_sync_id=capture_client_sync_id)
            .values("id", "property_id")
            .first()
        )
        if resolved is None or resolved["property_id"] != prop.id:
            # Anti-IDOR : même réponse neutre si la capture appartient à une autre propriété
            raise MediaUploadError(
                "Capture introuvable pour cette propriété.",
                code="CAPTURE_NOT_FOUND",
            )
        target_capture_id = resolved["id"]

    visit_id = Capture.objects.filter(pk=target_capture_id).values_list("visit_id", flat=True).first()
    locked_visit = None
    if visit_id is not None:
        locked_visit = Visit.objects.select_for_update(of=("self",)).get(pk=visit_id)
    locked_capture = (
        Capture.objects.select_for_update(of=("self",))
        .select_related("property", "visit")
        .get(pk=target_capture_id)
    )
    if locked_visit is not None and locked_visit.status in _LOCKED_VISIT_STATUSES:
        raise MediaUploadError(
            "Impossible de téléverser un média sur une visite validée ou archivée.",
            code="VISIT_LOCKED",
        )
    return locked_capture, locked_visit


def _reconcile_staged_file_offset(
    session: MediaUploadSession, storage: MediaStorageBackend
) -> int:
    """
    Aligne la taille du fichier .staging sur bytes_received commités en base :
    - Si un crash a tronqué le fichier disque : ramène bytes_received à la taille réelle disque.
    - Si un crash a laissé des octets non commités après bytes_received : tronque le fichier disque.
    """
    disk_size = storage.staged_size(session.staging_key)
    if disk_size < session.bytes_received:
        session.bytes_received = disk_size
        session.save(update_fields=["bytes_received", "updated_at"])
    elif disk_size > session.bytes_received:
        storage.truncate_staged(session.staging_key, session.bytes_received)
    return session.bytes_received


def _session_matches_init_request(
    *,
    session: MediaUploadSession,
    asset: MediaAsset,
    capture_id: UUID,
    media_kind: str,
    normalized_mime: str,
    file_size_bytes: int,
    expected_sha256: str,
) -> bool:
    return (
        session.capture_id == capture_id
        and asset.media_kind == media_kind
        and asset.mime_type == normalized_mime
        and session.expected_size_bytes == file_size_bytes
        and session.expected_sha256 == expected_sha256
    )


def _mark_session_failed(
    *,
    session_id: UUID,
    media_asset_id: UUID | None,
    failure_code: str,
    failure_reason: str,
    storage: MediaStorageBackend,
    staging_key: str,
    target_session_status: str = MediaUploadSessionStatus.FAILED,
) -> None:
    """Persiste l'échec/expiration dans une transaction dédiée et nettoie le fichier .staging."""
    with transaction.atomic():
        if media_asset_id is not None:
            asset = (
                MediaAsset.objects.select_for_update(of=("self",))
                .filter(pk=media_asset_id)
                .first()
            )
            if asset is not None and asset.upload_status != MediaUploadStatus.UPLOADED_VERIFIED:
                asset.upload_status = MediaUploadStatus.FAILED
                asset.save(update_fields=["upload_status", "updated_at"])
        session = MediaUploadSession.objects.select_for_update(of=("self",)).get(pk=session_id)
        if session.status in _ACTIVE_SESSION_STATUSES:
            session.status = target_session_status
            session.failure_code = failure_code[:64]
            session.failure_reason = failure_reason[:255]
            session.save(update_fields=["status", "failure_code", "failure_reason", "updated_at"])
    try:
        storage.cleanup_staged(staging_key)
    except Exception:
        pass


def get_authorized_upload_session_or_403(
    actor: User, session_id: UUID | str
) -> MediaUploadSession:
    """Résout une MediaUploadSession par UUID après contrôle RBAC strict (anti-IDOR)."""
    if not actor.is_authenticated or not actor.is_active:
        raise PermissionDenied("Authentification requise.")
    session = get_object_or_404(
        MediaUploadSession.objects.select_related(
            "property", "capture", "capture__visit", "media_asset", "initiated_by"
        ),
        pk=session_id,
    )
    _require_conduct_visit_permission(actor, session.property)
    return session


def init_media_upload(
    *,
    actor: User,
    prop: Property,
    operation_id: UUID,
    client_sync_id: UUID,
    media_kind: str,
    original_filename: str,
    mime_type: str,
    file_size_bytes: int,
    expected_sha256: str,
    storage: MediaStorageBackend,
    capture: Capture | None = None,
    capture_client_sync_id: UUID | None = None,
    client_captured_at: datetime | None = None,
    sort_order: int = 0,
    duration_ms: int | None = None,
    width: int | None = None,
    height: int | None = None,
    retention_until: datetime | None = None,
    chunk_size_bytes: int | None = None,
    session_ttl_seconds: int | None = None,
) -> MediaUploadInitResult:
    """
    Phase 1 — Initialise ou reprend une session de téléversement binaire résumable.
    - Défaut de confidentialité strictement INTERNAL_ONLY.
    - Valide RBAC, MIME/taille (3.3A), SHA-256 déclaré, CLOCK_SKEW (3.2C) et verrouillage visite.
    - Reprise exacte sur session active existante (même client_sync_id) avec réconciliation disque.
    - Retourne IDEMPOTENT_REPLAY si le média (client_sync_id) est déjà UPLOADED_VERIFIED.
    """
    _require_conduct_visit_permission(actor, prop)

    normalized_mime, safe_ext = _validate_media_metadata(
        media_kind=media_kind,
        mime_type=mime_type,
        file_size_bytes=file_size_bytes,
    )
    normalized_sha256 = _normalize_sha256(expected_sha256)
    resolved_chunk_size = _resolve_chunk_size(chunk_size_bytes)
    ttl = _resolve_session_ttl(session_ttl_seconds)

    if sort_order < 0:
        raise MediaUploadError("sort_order doit être positif ou nul.", code="INVALID_SORT_ORDER")

    entity_type = _entity_type_for_media_kind(media_kind)
    captured_at, server_now, clock_skew = _validate_client_timestamp(
        client_captured_at=client_captured_at,
        entity_type=entity_type,
        client_sync_id=client_sync_id,
    )
    safe_filename = _sanitize_original_filename(original_filename, safe_ext)

    with transaction.atomic():
        # Vérifie que operation_id n'a pas déjà été consommé comme reçu finalisé
        existing_receipt = SyncOperationReceipt.objects.filter(operation_id=operation_id).first()
        if existing_receipt is not None:
            raise SyncConflictError(
                "Cet identifiant d'opération ne peut pas être réutilisé.",
                code="OPERATION_ID_REUSED",
                entity_type=entity_type,
                server_state={},
            )

        locked_capture, _ = _resolve_and_lock_capture(
            prop=prop,
            capture=capture,
            capture_client_sync_id=capture_client_sync_id,
        )

        # Idempotence sur init_operation_id
        existing_op_session = (
            MediaUploadSession.objects.select_for_update(of=("self",))
            .select_related("media_asset", "capture")
            .filter(init_operation_id=operation_id)
            .first()
        )
        if existing_op_session is not None:
            if existing_op_session.property_id != prop.id:
                raise SyncConflictError(
                    "Cet identifiant d'opération ne peut pas être réutilisé.",
                    code="OPERATION_ID_REUSED",
                    entity_type=entity_type,
                    server_state={},
                )
            if existing_op_session.media_asset is None:
                raise SyncConflictError(
                    "Cet operation_id d'initialisation correspond à un média déjà supprimé.",
                    code="OPERATION_ID_REUSED",
                    entity_type=entity_type,
                    server_state={"session_id": str(existing_op_session.id)},
                )
            if not _session_matches_init_request(
                session=existing_op_session,
                asset=existing_op_session.media_asset,
                capture_id=locked_capture.id,
                media_kind=media_kind,
                normalized_mime=normalized_mime,
                file_size_bytes=file_size_bytes,
                expected_sha256=normalized_sha256,
            ):
                raise SyncConflictError(
                    "Cet operation_id d'initialisation a déjà été utilisé avec une autre charge utile.",
                    code="OPERATION_ID_REUSED",
                    entity_type=entity_type,
                    entity_id=str(existing_op_session.media_asset_id),
                    client_sync_id=existing_op_session.client_sync_id,
                    server_state={"session_id": str(existing_op_session.id)},
                )
            if existing_op_session.media_asset.upload_status == MediaUploadStatus.UPLOADED_VERIFIED:
                return MediaUploadInitResult(
                    status=SyncOutcome.IDEMPOTENT_REPLAY,
                    session=existing_op_session,
                    media_asset=existing_op_session.media_asset,
                    capture=locked_capture,
                    expected_offset=existing_op_session.expected_size_bytes,
                    chunk_size_bytes=existing_op_session.chunk_size_bytes,
                    resumed=False,
                    already_verified=True,
                )
            if (
                existing_op_session.status in _ACTIVE_SESSION_STATUSES
                and existing_op_session.expires_at > server_now
            ):
                reconciled = _reconcile_staged_file_offset(existing_op_session, storage)
                return MediaUploadInitResult(
                    status=SyncOutcome.IDEMPOTENT_REPLAY,
                    session=existing_op_session,
                    media_asset=existing_op_session.media_asset,
                    capture=locked_capture,
                    expected_offset=reconciled,
                    chunk_size_bytes=existing_op_session.chunk_size_bytes,
                    resumed=True,
                    already_verified=False,
                )

        # Résolution / reprise / replay sur client_sync_id du MediaAsset
        existing_asset = (
            MediaAsset.objects.select_for_update(of=("self",))
            .select_related("capture")
            .filter(client_sync_id=client_sync_id)
            .first()
        )
        if existing_asset is not None:
            if existing_asset.property_id != prop.id:
                raise SyncConflictError(
                    "Cet identifiant client_sync_id ne peut pas être utilisé.",
                    code="CLIENT_SYNC_ID_CONFLICT",
                    entity_type=entity_type,
                    server_state={},
                )

            if existing_asset.upload_status == MediaUploadStatus.UPLOADED_VERIFIED:
                if (
                    existing_asset.capture_id == locked_capture.id
                    and existing_asset.media_kind == media_kind
                    and existing_asset.mime_type == normalized_mime
                    and existing_asset.file_size_bytes == file_size_bytes
                    and existing_asset.sha256 == normalized_sha256
                ):
                    completed_session = (
                        MediaUploadSession.objects.filter(
                            media_asset=existing_asset,
                            status=MediaUploadSessionStatus.COMPLETED,
                        )
                        .order_by("-completed_at")
                        .first()
                    )
                    return MediaUploadInitResult(
                        status=SyncOutcome.IDEMPOTENT_REPLAY,
                        session=completed_session,
                        media_asset=existing_asset,
                        capture=locked_capture,
                        expected_offset=existing_asset.file_size_bytes,
                        chunk_size_bytes=(
                            completed_session.chunk_size_bytes
                            if completed_session
                            else resolved_chunk_size
                        ),
                        resumed=False,
                        already_verified=True,
                    )
                raise SyncConflictError(
                    "Ce client_sync_id correspond déjà à un média vérifié différent.",
                    code="CLIENT_SYNC_ID_CONFLICT",
                    entity_type=entity_type,
                    entity_id=str(existing_asset.id),
                    client_sync_id=client_sync_id,
                    current_revision=existing_asset.revision,
                    server_state={
                        "upload_status": existing_asset.upload_status,
                        "revision": existing_asset.revision,
                    },
                )

            # Vérifie s'il existe déjà une session active pour cet actif non vérifié
            active_session = (
                MediaUploadSession.objects.select_for_update(of=("self",))
                .filter(media_asset=existing_asset, status__in=_ACTIVE_SESSION_STATUSES)
                .first()
            )
            if active_session is not None:
                if active_session.expires_at <= server_now:
                    active_session.status = MediaUploadSessionStatus.EXPIRED
                    active_session.failure_code = "SESSION_EXPIRED"
                    active_session.failure_reason = "Session expirée avant finalisation."
                    active_session.save(
                        update_fields=["status", "failure_code", "failure_reason", "updated_at"]
                    )
                    storage.cleanup_staged(active_session.staging_key)
                else:
                    if not _session_matches_init_request(
                        session=active_session,
                        asset=existing_asset,
                        capture_id=locked_capture.id,
                        media_kind=media_kind,
                        normalized_mime=normalized_mime,
                        file_size_bytes=file_size_bytes,
                        expected_sha256=normalized_sha256,
                    ):
                        raise SyncConflictError(
                            "Une session active existe déjà pour ce client_sync_id avec des métadonnées différentes.",
                            code="CLIENT_SYNC_ID_CONFLICT",
                            entity_type=entity_type,
                            entity_id=str(existing_asset.id),
                            client_sync_id=client_sync_id,
                            server_state={
                                "session_id": str(active_session.id),
                                "bytes_received": active_session.bytes_received,
                            },
                        )
                    reconciled_offset = _reconcile_staged_file_offset(active_session, storage)
                    return MediaUploadInitResult(
                        status=SyncOutcome.IDEMPOTENT_REPLAY,
                        session=active_session,
                        media_asset=existing_asset,
                        capture=locked_capture,
                        expected_offset=reconciled_offset,
                        chunk_size_bytes=active_session.chunk_size_bytes,
                        resumed=True,
                        already_verified=False,
                    )

            # Réinitialisation propre après session FAILED / EXPIRED sur le même client_sync_id
            if existing_asset.capture_id != locked_capture.id:
                raise SyncConflictError(
                    "Impossible de réattacher un média existant à une autre capture.",
                    code="CLIENT_SYNC_ID_CONFLICT",
                    entity_type=entity_type,
                    entity_id=str(existing_asset.id),
                    client_sync_id=client_sync_id,
                    server_state={"capture_id": str(existing_asset.capture_id)},
                )

            existing_asset.media_kind = media_kind
            existing_asset.original_filename = safe_filename
            existing_asset.mime_type = normalized_mime
            existing_asset.file_size_bytes = file_size_bytes
            existing_asset.sha256 = ""
            existing_asset.storage_backend = storage.backend_name
            existing_asset.original_storage_key = _build_original_storage_key(
                locked_capture, existing_asset.id, safe_ext
            )
            existing_asset.upload_status = MediaUploadStatus.INITIATED
            existing_asset.visibility = VisibilityLevel.INTERNAL_ONLY
            existing_asset.sort_order = sort_order
            existing_asset.duration_ms = duration_ms
            existing_asset.width = width
            existing_asset.height = height
            existing_asset.retention_until = retention_until
            existing_asset.client_captured_at = captured_at or server_now
            existing_asset.full_clean()
            existing_asset.save()
            target_asset = existing_asset
        else:
            media_id = uuid.uuid4()
            final_storage_key = _build_original_storage_key(locked_capture, media_id, safe_ext)
            target_asset = MediaAsset(
                id=media_id,
                property=prop,
                capture=locked_capture,
                uploaded_by=actor,
                media_kind=media_kind,
                upload_status=MediaUploadStatus.INITIATED,
                visibility=VisibilityLevel.INTERNAL_ONLY,
                sort_order=sort_order,
                original_filename=safe_filename,
                mime_type=normalized_mime,
                file_size_bytes=file_size_bytes,
                sha256="",
                storage_backend=storage.backend_name,
                original_storage_key=final_storage_key,
                duration_ms=duration_ms,
                width=width,
                height=height,
                retention_until=retention_until,
                client_captured_at=captured_at or server_now,
                client_sync_id=client_sync_id,
            )
            target_asset.full_clean()
            target_asset.save()

        session_id = uuid.uuid4()
        session = MediaUploadSession(
            id=session_id,
            property=prop,
            capture=locked_capture,
            media_asset=target_asset,
            initiated_by=actor,
            status=MediaUploadSessionStatus.INITIATED,
            init_operation_id=operation_id,
            client_sync_id=client_sync_id,
            expected_size_bytes=file_size_bytes,
            expected_sha256=normalized_sha256,
            chunk_size_bytes=resolved_chunk_size,
            bytes_received=0,
            chunks_received=0,
            staging_key=f"uploads/{session_id}.part",
            expires_at=server_now + ttl,
            client_captured_at=captured_at,
            clock_skew_seconds=clock_skew,
        )
        session.full_clean()
        session.save()

        return MediaUploadInitResult(
            status=SyncOutcome.CREATED,
            session=session,
            media_asset=target_asset,
            capture=locked_capture,
            expected_offset=0,
            chunk_size_bytes=session.chunk_size_bytes,
            resumed=False,
            already_verified=False,
        )


def upload_media_chunk(
    *,
    actor: User,
    session_id: UUID,
    offset: int,
    chunk_bytes: bytes,
    storage: MediaStorageBackend,
    chunk_sha256: str | None = None,
) -> MediaUploadChunkResult:
    """
    Phase 2 — Reçoit un bloc binaire séquentiel dans .staging avec reprise exacte et idempotence :
    - Vérifie RBAC, verrouillage de visite, expiration, taille de bloc et SHA-256 de bloc optionnel.
    - Bloc déjà reçu à l'identique (ACK perdu) -> réponse 200 duplicate_chunk=True sans corruption.
    - Bloc hors ordre (gap) ou contenu divergent sur un offset déjà écrit -> CHUNK_OFFSET_CONFLICT.
    """
    session_ref = get_authorized_upload_session_or_403(actor, session_id)

    if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
        raise MediaUploadError("L'offset doit être un entier positif ou nul.", code="INVALID_OFFSET")
    if not isinstance(chunk_bytes, (bytes, bytearray)) or len(chunk_bytes) == 0:
        raise MediaUploadError("Le bloc binaire ne peut pas être vide.", code="EMPTY_CHUNK")

    raw_chunk = bytes(chunk_bytes)
    if chunk_sha256 is not None:
        expected_chunk_sha = _normalize_sha256(chunk_sha256, field_name="chunk_sha256")
        if hashlib.sha256(raw_chunk).hexdigest() != expected_chunk_sha:
            raise MediaUploadError(
                "L'empreinte SHA-256 du bloc ne correspond pas aux octets reçus.",
                code="CHUNK_CHECKSUM_MISMATCH",
            )

    expired_info: tuple[UUID, UUID, str] | None = None

    with transaction.atomic():
        visit_id = session_ref.capture.visit_id
        locked_visit = None
        if visit_id is not None:
            locked_visit = Visit.objects.select_for_update(of=("self",)).get(pk=visit_id)
        Capture.objects.select_for_update(of=("self",)).get(pk=session_ref.capture_id)
        current_media_asset_id = (
            MediaUploadSession.objects.filter(pk=session_ref.pk)
            .values_list("media_asset_id", flat=True)
            .first()
        )
        locked_asset = None
        if current_media_asset_id is not None:
            locked_asset = MediaAsset.objects.select_for_update(of=("self",)).get(
                pk=current_media_asset_id
            )
        locked_session = (
            MediaUploadSession.objects.select_for_update(of=("self",))
            .select_related("property", "capture", "media_asset")
            .get(pk=session_ref.pk)
        )
        if locked_asset is None or locked_session.media_asset_id is None:
            raise MediaUploadError(
                "Le média associé à cette session n'existe plus.",
                code="SESSION_NOT_ACTIVE",
            )

        if locked_visit is not None and locked_visit.status in _LOCKED_VISIT_STATUSES:
            raise MediaUploadError(
                "Impossible de transférer un bloc sur une visite validée ou archivée.",
                code="VISIT_LOCKED",
            )

        if locked_session.status == MediaUploadSessionStatus.EXPIRED:
            raise MediaUploadError("Cette session de téléversement est expirée.", code="SESSION_EXPIRED")
        if locked_session.status not in _ACTIVE_SESSION_STATUSES:
            raise MediaUploadError(
                f"Impossible d'envoyer un bloc sur une session en statut {locked_session.status}.",
                code="SESSION_NOT_ACTIVE",
            )

        if timezone.now() >= locked_session.expires_at:
            expired_info = (locked_session.id, locked_asset.id, locked_session.staging_key)
        else:
            if len(raw_chunk) > locked_session.chunk_size_bytes:
                raise MediaUploadError(
                    f"La taille du bloc ({len(raw_chunk)}) dépasse la limite autorisée ({locked_session.chunk_size_bytes}).",
                    code="CHUNK_TOO_LARGE",
                )

            if offset + len(raw_chunk) > locked_session.expected_size_bytes:
                raise MediaUploadError(
                    "Le bloc dépasse la taille totale attendue du fichier.",
                    code="SIZE_EXCEEDED",
                )

            current_offset = _reconcile_staged_file_offset(locked_session, storage)
            entity_type = _entity_type_for_media_kind(locked_asset.media_kind)

            # Rejeu d'un bloc déjà reçu (perte d'ACK réseau)
            if offset < current_offset:
                if offset + len(raw_chunk) <= current_offset:
                    existing_slice = storage.read_staged_slice(
                        locked_session.staging_key, offset=offset, length=len(raw_chunk)
                    )
                    if existing_slice == raw_chunk:
                        remaining = locked_session.expected_size_bytes - current_offset
                        return MediaUploadChunkResult(
                            session=locked_session,
                            bytes_received=current_offset,
                            expected_size_bytes=locked_session.expected_size_bytes,
                            remaining_bytes=remaining,
                            is_complete=(remaining == 0),
                            duplicate_chunk=True,
                        )
                raise SyncConflictError(
                    f"Offset de bloc incompatible (reçu : {offset}, attendu : {current_offset}).",
                    code="CHUNK_OFFSET_CONFLICT",
                    entity_type=entity_type,
                    entity_id=str(locked_asset.id),
                    client_sync_id=locked_session.client_sync_id,
                    server_state={"expected_offset": current_offset},
                )

            if offset > current_offset:
                raise SyncConflictError(
                    f"Bloc hors séquence (reçu : {offset}, attendu : {current_offset}).",
                    code="CHUNK_OFFSET_CONFLICT",
                    entity_type=entity_type,
                    entity_id=str(locked_asset.id),
                    client_sync_id=locked_session.client_sync_id,
                    server_state={"expected_offset": current_offset},
                )

            new_offset = storage.append_staged_chunk(
                locked_session.staging_key, offset=offset, chunk=raw_chunk
            )
            locked_session.bytes_received = new_offset
            locked_session.chunks_received += 1
            locked_session.status = MediaUploadSessionStatus.UPLOADING
            locked_session.save(
                update_fields=["bytes_received", "chunks_received", "status", "updated_at"]
            )
            if locked_asset.upload_status == MediaUploadStatus.INITIATED:
                locked_asset.upload_status = MediaUploadStatus.UPLOADING
                locked_asset.save(update_fields=["upload_status", "updated_at"])

            remaining = locked_session.expected_size_bytes - new_offset
            return MediaUploadChunkResult(
                session=locked_session,
                bytes_received=new_offset,
                expected_size_bytes=locked_session.expected_size_bytes,
                remaining_bytes=remaining,
                is_complete=(remaining == 0),
                duplicate_chunk=False,
            )

    if expired_info is not None:
        exp_sid, exp_mid, exp_key = expired_info
        _mark_session_failed(
            session_id=exp_sid,
            media_asset_id=exp_mid,
            failure_code="SESSION_EXPIRED",
            failure_reason="Session expirée avant la réception du bloc.",
            storage=storage,
            staging_key=exp_key,
            target_session_status=MediaUploadSessionStatus.EXPIRED,
        )
        raise MediaUploadError("Cette session de téléversement est expirée.", code="SESSION_EXPIRED")

    raise AssertionError("État inatteignable dans upload_media_chunk.")


def finalize_media_upload(
    *,
    actor: User,
    session_id: UUID,
    operation_id: UUID,
    storage: MediaStorageBackend,
    client_captured_at: datetime | None = None,
    metadata: dict[str, Any] | None = None,
) -> SyncResult:
    """
    Phase 3 — Finalise un téléversement résumable en vérifiant taille, SHA-256 et magic bytes,
    puis promeut atomiquement le fichier et persiste MediaAsset (UPLOADED_VERIFIED),
    MediaUploadSession (COMPLETED), SyncOperationReceipt et ActivityLog.
    """
    session = get_authorized_upload_session_or_403(actor, session_id)
    asset = session.media_asset
    if asset is None:
        raise MediaUploadError(
            "Le média associé à cette session n'existe plus.",
            code="SESSION_NOT_ACTIVE",
        )
    prop = session.property
    entity_type = _entity_type_for_media_kind(asset.media_kind)
    extra_metadata = _sanitize_receipt_metadata(metadata)
    payload_sha256 = _canonical_finalize_payload_sha256(session=session, asset=asset)

    # 1. Idempotence atomique via SyncOperationReceipt (gère aussi anti-IDOR cross-propriété)
    replay = _resolve_existing_operation_receipt(
        operation_id=operation_id,
        expected_entity_type=entity_type,
        expected_operation_type=SyncOperationType.CREATE,
        expected_property_id=prop.id,
        payload_sha256=payload_sha256,
        expected_target_id=asset.id,
    )
    if replay is not None:
        return replay

    # 2. Validation CLOCK_SKEW si horodatage fourni à la finalisation
    if client_captured_at is not None:
        effective_captured_at, server_now, effective_skew = _validate_client_timestamp(
            client_captured_at=client_captured_at,
            entity_type=entity_type,
            client_sync_id=asset.client_sync_id,
        )
    else:
        server_now = timezone.now()
        effective_captured_at = session.client_captured_at or asset.client_captured_at
        effective_skew = session.clock_skew_seconds

    # 3. Session déjà finalisée (ex. rejeu avec un nouvel operation_id après perte de réponse)
    if (
        session.status == MediaUploadSessionStatus.COMPLETED
        and asset.upload_status == MediaUploadStatus.UPLOADED_VERIFIED
    ):
        initial_receipt = (
            SyncOperationReceipt.objects.filter(
                entity_type=entity_type,
                target_object_id=asset.id,
                operation_type=SyncOperationType.CREATE,
            )
            .order_by("created_at")
            .first()
        )
        return _build_client_sync_replay_result(
            entity_type=entity_type,
            existing=asset,
            client_sync_id=asset.client_sync_id or session.client_sync_id or asset.id,
            operation_id=initial_receipt.operation_id if initial_receipt else operation_id,
            initial_receipt=initial_receipt,
            captured_at=effective_captured_at,
            skew=effective_skew,
        )

    if session.status == MediaUploadSessionStatus.EXPIRED or server_now >= session.expires_at:
        _mark_session_failed(
            session_id=session.id,
            media_asset_id=asset.id,
            failure_code="SESSION_EXPIRED",
            failure_reason="Session expirée avant finalisation.",
            storage=storage,
            staging_key=session.staging_key,
            target_session_status=MediaUploadSessionStatus.EXPIRED,
        )
        raise MediaUploadError("Cette session de téléversement est expirée.", code="SESSION_EXPIRED")

    if session.status not in _ACTIVE_SESSION_STATUSES:
        raise MediaUploadError(
            f"Impossible de finaliser une session en statut {session.status}.",
            code="SESSION_NOT_ACTIVE",
        )

    if session.capture.visit_id is not None:
        visit_status = (
            Visit.objects.filter(pk=session.capture.visit_id).values_list("status", flat=True).first()
        )
        if visit_status in _LOCKED_VISIT_STATUSES:
            raise MediaUploadError(
                "Impossible de finaliser un média sur une visite validée ou archivée.",
                code="VISIT_LOCKED",
            )

    if session.bytes_received != session.expected_size_bytes:
        raise MediaUploadError(
            f"Téléversement incomplet ({session.bytes_received}/{session.expected_size_bytes} octets reçus).",
            code="INCOMPLETE_UPLOAD",
            details={
                "bytes_received": session.bytes_received,
                "expected_size_bytes": session.expected_size_bytes,
            },
        )

    # 4. Vérification intégrité disque (taille réelle, SHA-256 en streaming et magic bytes)
    try:
        actual_sha256, actual_size = storage.hash_and_measure_staged(session.staging_key)
    except MediaStorageError as exc:
        _mark_session_failed(
            session_id=session.id,
            media_asset_id=asset.id,
            failure_code="STAGING_MISSING",
            failure_reason=str(exc),
            storage=storage,
            staging_key=session.staging_key,
        )
        raise MediaUploadError(
            "Le fichier temporaire en staging est introuvable ou illisible.",
            code="STAGING_MISSING",
        ) from exc

    if actual_size != session.expected_size_bytes:
        _mark_session_failed(
            session_id=session.id,
            media_asset_id=asset.id,
            failure_code="SIZE_MISMATCH",
            failure_reason=f"Taille disque {actual_size} != attendue {session.expected_size_bytes}.",
            storage=storage,
            staging_key=session.staging_key,
        )
        raise MediaUploadError(
            "La taille réelle du fichier ne correspond pas à la taille déclarée.",
            code="SIZE_MISMATCH",
        )

    if actual_sha256 != session.expected_sha256:
        _mark_session_failed(
            session_id=session.id,
            media_asset_id=asset.id,
            failure_code="CHECKSUM_MISMATCH",
            failure_reason="Empreinte SHA-256 réelle différente de l'empreinte déclarée.",
            storage=storage,
            staging_key=session.staging_key,
        )
        raise MediaUploadError(
            "L'empreinte SHA-256 calculée ne correspond pas à l'empreinte attendue.",
            code="CHECKSUM_MISMATCH",
        )

    head_bytes = storage.read_staged_slice(
        session.staging_key, offset=0, length=MAGIC_BYTES_HEAD_LENGTH
    )
    if not _matches_magic_bytes(asset.mime_type, head_bytes):
        _mark_session_failed(
            session_id=session.id,
            media_asset_id=asset.id,
            failure_code="INVALID_MAGIC_BYTES",
            failure_reason=f"Magic bytes invalides pour {asset.mime_type}.",
            storage=storage,
            staging_key=session.staging_key,
        )
        raise MediaUploadError(
            f"Signature binaire (magic bytes) invalide pour le type MIME {asset.mime_type}.",
            code="INVALID_MAGIC_BYTES",
        )

    # 5. Promotion atomique vers la clé finale immuable
    final_storage_key = asset.original_storage_key
    final_info = storage.promote_staged(session.staging_key, final_storage_key)
    if final_info.sha256 != session.expected_sha256 or final_info.file_size_bytes != session.expected_size_bytes:
        storage.delete_key(final_storage_key)
        raise MediaUploadError(
            "Échec de vérification d'intégrité après promotion du fichier.",
            code="CHECKSUM_MISMATCH",
        )

    # 6. Transaction DB atomique + compensation physique immédiate en cas d'échec
    try:
        with transaction.atomic():
            locked_visit = None
            if session.capture.visit_id is not None:
                locked_visit = Visit.objects.select_for_update(of=("self",)).get(
                    pk=session.capture.visit_id
                )
            locked_capture = Capture.objects.select_for_update(of=("self",)).get(
                pk=session.capture_id
            )
            locked_asset = MediaAsset.objects.select_for_update(of=("self",)).get(pk=asset.pk)
            locked_session = MediaUploadSession.objects.select_for_update(of=("self",)).get(
                pk=session.pk
            )

            if locked_visit is not None and locked_visit.status in _LOCKED_VISIT_STATUSES:
                raise MediaUploadError(
                    "Impossible de finaliser un média sur une visite validée ou archivée.",
                    code="VISIT_LOCKED",
                )

            # Re-vérification idempotente sous verrou
            locked_replay = _resolve_existing_operation_receipt(
                operation_id=operation_id,
                expected_entity_type=entity_type,
                expected_operation_type=SyncOperationType.CREATE,
                expected_property_id=prop.id,
                payload_sha256=payload_sha256,
                expected_target_id=locked_asset.id,
            )
            if locked_replay is not None:
                return locked_replay

            locked_asset.sha256 = final_info.sha256
            locked_asset.file_size_bytes = final_info.file_size_bytes
            locked_asset.storage_backend = final_info.storage_backend
            locked_asset.original_storage_key = final_info.storage_key
            locked_asset.upload_status = MediaUploadStatus.UPLOADED_VERIFIED
            locked_asset.client_captured_at = effective_captured_at or server_now
            locked_asset.full_clean()
            locked_asset.save()

            locked_session.status = MediaUploadSessionStatus.COMPLETED
            locked_session.finalize_operation_id = operation_id
            locked_session.completed_at = server_now
            locked_session.save(
                update_fields=["status", "finalize_operation_id", "completed_at", "updated_at"]
            )

            receipt_metadata = {
                **extra_metadata,
                "media_kind": locked_asset.media_kind,
                "mime_type": locked_asset.mime_type,
                "file_size_bytes": locked_asset.file_size_bytes,
                "source": extra_metadata.get("source", "resumable_upload"),
            }
            _record_sync_receipt(
                operation_id=operation_id,
                client_sync_id=locked_asset.client_sync_id,
                entity_type=entity_type,
                operation_type=SyncOperationType.CREATE,
                prop=prop,
                target_object_id=locked_asset.id,
                actor=actor,
                payload_sha256=payload_sha256,
                expected_revision=None,
                resulting_revision=locked_asset.revision,
                client_captured_at=effective_captured_at,
                server_received_at=server_now,
                clock_skew_seconds=effective_skew,
                metadata=receipt_metadata,
            )

            record_activity(
                prop=prop,
                actor=actor,
                event_type=ActivityEventType.MEDIA_UPLOADED,
                target_object=locked_asset,
                summary=(
                    f"Média vérifié et archivé par transfert résumable "
                    f"({locked_asset.media_kind}, {locked_asset.file_size_bytes} octets)."
                ),
                visibility=VisibilityLevel.INTERNAL_ONLY,
                payload={
                    "capture_id": str(locked_capture.id),
                    "visit_id": str(locked_capture.visit_id) if locked_capture.visit_id else None,
                    "media_kind": locked_asset.media_kind,
                    "mime_type": locked_asset.mime_type,
                    "file_size_bytes": locked_asset.file_size_bytes,
                    "sha256": locked_asset.sha256,
                    "visibility": locked_asset.visibility,
                    "revision": locked_asset.revision,
                    "operation_id": str(operation_id),
                    "source": "resumable_upload",
                },
            )

            return SyncResult(
                status=SyncOutcome.CREATED,
                entity_type=entity_type,
                entity_id=str(locked_asset.id),
                client_sync_id=(
                    str(locked_asset.client_sync_id) if locked_asset.client_sync_id else None
                ),
                operation_id=str(operation_id),
                revision=locked_asset.revision,
                obj=locked_asset,
                client_captured_at=effective_captured_at,
                server_synced_at=server_now,
                clock_skew_seconds=effective_skew,
            )
    except BaseException:
        # Compensation physique immédiate : aucun fichier promu orphelin après rollback DB
        try:
            storage.delete_key(final_storage_key)
        except Exception:
            pass
        try:
            storage.cleanup_staged(session.staging_key)
        except Exception:
            pass
        raise


def cleanup_expired_upload_sessions(
    *,
    storage: MediaStorageBackend,
    now: datetime | None = None,
) -> dict[str, int]:
    """
    Expire les sessions INITIATED/UPLOADING dépassées, marque leurs MediaAsset non vérifiés
    en FAILED et supprime leurs fichiers temporaires .staging. Ne touche jamais aux médias vérifiés.
    """
    reference_now = now or timezone.now()
    expired_sessions = 0
    cleaned_staged_files = 0

    candidates = list(
        MediaUploadSession.objects.filter(
            status__in=_ACTIVE_SESSION_STATUSES,
            expires_at__lte=reference_now,
        ).values_list("id", "media_asset_id", "staging_key")
    )
    for sid, mid, staging_key in candidates:
        _mark_session_failed(
            session_id=sid,
            media_asset_id=mid,
            failure_code="SESSION_EXPIRED",
            failure_reason="Session expirée nettoyée par maintenance.",
            storage=storage,
            staging_key=staging_key,
            target_session_status=MediaUploadSessionStatus.EXPIRED,
        )
        expired_sessions += 1

    # Nettoie également d'éventuels fichiers .staging résiduels de sessions FAILED / EXPIRED / ABORTED
    terminal_keys = MediaUploadSession.objects.filter(
        status__in={
            MediaUploadSessionStatus.FAILED,
            MediaUploadSessionStatus.EXPIRED,
            MediaUploadSessionStatus.ABORTED,
        }
    ).values_list("staging_key", flat=True)
    for key in terminal_keys:
        if storage.cleanup_staged(key):
            cleaned_staged_files += 1

    return {
        "expired_sessions": expired_sessions,
        "cleaned_staged_files": cleaned_staged_files,
    }
