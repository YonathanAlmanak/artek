"""
Moteur de synchronisation hors-ligne et de gestion des conflits — Cycle 3.2C.

Principes directeurs :
- Idempotence atomique via SyncOperationReceipt (operation_id unique global + payload_sha256).
- Prévention des doublons via client_sync_id (identifiant stable d'entité cliente) et verrous
  transactionnels SELECT ... FOR UPDATE (toujours Visit avant Observation pour éviter tout deadlock).
- Zéro écrasement silencieux : contrôle optimiste strict via expected_revision / revision serveur.
- Anti-IDOR strict : permissions vérifiées en amont, aucune fuite d'existence inter-propriété.
- Horodatages : client_captured_at timezone-aware, passé illimité, tolérance future max +5 min
  (conflit CLOCK_SKEW récupérable), server_received_at exclusivement généré par le serveur.
- Enveloppe extensible (SyncEntityType + payload_sha256) prête pour photo, audio, vidéo et texte.
- Journalisation ActivityLog (3.2D) :
  * Les opérations synchronisées appliquées propagent source='offline_sync' et operation_id vers
    services.py (1 seul ActivityLog atomique ; 0 doublon sur IDEMPOTENT_REPLAY).
  * Dans sync_visit_batch, les conflits sont journalisés en INTERNAL_ONLY (SYNC_CONFLICT_DETECTED)
    après le rollback du savepoint de l'opération en conflit.
  * Limite assumée (3.2D) : les appels unitaires directs (sync_create_* / sync_update_* hors lot)
    qui lèvent SyncConflictError ne journalisent pas de conflit hors transaction afin de ne jamais
    compromettre l'atomicité ; évolution possible ultérieurement si un audit hors-transaction est requis.
"""

import hashlib
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid4

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import models, transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.core.models import VisibilityLevel
from apps.inspections.models import (
    InspectionPoint,
    InspectionTemplate,
    MediaAsset,
    Observation,
    SyncConflictError,
    SyncEntityType,
    SyncOperationReceipt,
    SyncOperationType,
    Visit,
    VisitStatus,
)
from apps.inspections.services import (
    _lock_visit_for_transition,
    _observation_conflict_state,
    _require_conduct_visit_permission,
    _visit_conflict_state,
    create_observation,
    create_visit,
    update_observation,
    update_visit_content,
)
from apps.properties.models import Component, Equipment, Property, Space
from apps.timeline.models import ActivityEventType
from apps.timeline.services import record_activity

MAX_CLIENT_CLOCK_SKEW = timedelta(minutes=5)


class SyncOutcome(StrEnum):
    CREATED = "CREATED"
    UPDATED = "UPDATED"
    IDEMPOTENT_REPLAY = "IDEMPOTENT_REPLAY"
    CONFLICT = "CONFLICT"


@dataclass(frozen=True)
class SyncResult:
    status: SyncOutcome
    entity_type: SyncEntityType
    entity_id: str | None = None
    client_sync_id: str | None = None
    operation_id: str | None = None
    revision: int | None = None
    obj: Any = None
    client_captured_at: datetime | None = None
    server_synced_at: datetime | None = None
    clock_skew_seconds: float | None = None
    conflict_code: str | None = None
    expected_revision: int | None = None
    current_revision: int | None = None
    server_state: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SyncBatchResult:
    results: list[SyncResult] = field(default_factory=list)

    @property
    def has_conflicts(self) -> bool:
        return any(r.status == SyncOutcome.CONFLICT for r in self.results)


def _normalize_canonical_value(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, datetime):
        if value.tzinfo is not None and value.utcoffset() is not None:
            return value.astimezone(UTC).isoformat()
        return value.isoformat()
    if isinstance(value, models.Model):
        return str(value.pk)
    if isinstance(value, dict):
        return {str(k): _normalize_canonical_value(v) for k, v in sorted(value.items())}
    if isinstance(value, (list, tuple)):
        return [_normalize_canonical_value(v) for v in value]
    return str(value)


def compute_canonical_payload_sha256(payload: dict[str, Any]) -> str:
    """Calcule une empreinte SHA-256 déterministe (64 hex) d'une charge utile canonique."""
    normalized = _normalize_canonical_value(payload)
    serialized = json.dumps(normalized, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _validate_client_timestamp(
    *,
    client_captured_at: datetime | None,
    entity_type: SyncEntityType,
    client_sync_id: UUID | None = None,
) -> tuple[datetime | None, datetime, float | None]:
    """
    Valide la cohérence d'horodatage client/serveur :
    - server_now est toujours généré exclusivement côté serveur.
    - client_captured_at doit être timezone-aware.
    - Captures dans le passé acceptées sans limite arbitraire.
    - Futur au-delà de MAX_CLIENT_CLOCK_SKEW (+5 min) -> conflit structuré CLOCK_SKEW récupérable.
    """
    server_now = timezone.now()
    if client_captured_at is None:
        return None, server_now, None

    if client_captured_at.tzinfo is None or client_captured_at.utcoffset() is None:
        raise SyncConflictError(
            "L'horodatage client doit inclure un fuseau horaire (timezone-aware).",
            code="CLOCK_SKEW",
            entity_type=entity_type,
            client_sync_id=client_sync_id,
            server_state={
                "server_received_at": server_now.isoformat(),
                "max_future_skew_seconds": int(MAX_CLIENT_CLOCK_SKEW.total_seconds()),
                "retryable_after_correction": True,
            },
        )

    clock_skew_seconds = (server_now - client_captured_at).total_seconds()
    if client_captured_at - server_now > MAX_CLIENT_CLOCK_SKEW:
        raise SyncConflictError(
            "L'horodatage client dépasse la tolérance future maximale autorisée (+5 min).",
            code="CLOCK_SKEW",
            entity_type=entity_type,
            client_sync_id=client_sync_id,
            server_state={
                "server_received_at": server_now.isoformat(),
                "client_captured_at": client_captured_at.isoformat(),
                "clock_skew_seconds": clock_skew_seconds,
                "max_future_skew_seconds": int(MAX_CLIENT_CLOCK_SKEW.total_seconds()),
                "retryable_after_correction": True,
            },
        )

    return client_captured_at, server_now, clock_skew_seconds


def _resolve_existing_operation_receipt(
    *,
    operation_id: UUID | None,
    expected_entity_type: SyncEntityType,
    expected_operation_type: SyncOperationType,
    expected_property_id: UUID,
    payload_sha256: str,
    expected_target_id: UUID | None = None,
) -> SyncResult | None:
    """
    Vérifie si operation_id a déjà été appliqué :
    - Si propriété différente : lève OPERATION_ID_REUSED sans révéler aucune donnée de l'autre propriété.
    - Si payload ou contexte divergent : lève OPERATION_ID_REUSED.
    - Si identique : renvoie IDEMPOTENT_REPLAY avec la révision résultante initiale du reçu,
      même si l'entité a progressé vers une révision supérieure depuis.
    """
    if operation_id is None:
        return None

    receipt = SyncOperationReceipt.objects.filter(operation_id=operation_id).first()
    if receipt is None:
        return None

    # Anti-IDOR : ne jamais révéler l'existence ni aucun attribut d'une autre propriété
    if receipt.property_id != expected_property_id:
        raise SyncConflictError(
            "Cet identifiant d'opération ne peut pas être réutilisé.",
            code="OPERATION_ID_REUSED",
            entity_type=expected_entity_type,
            entity_id=None,
            client_sync_id=None,
            current_revision=None,
            server_state={},
        )

    if (
        receipt.entity_type != expected_entity_type
        or receipt.operation_type != expected_operation_type
        or receipt.payload_sha256 != payload_sha256
        or (expected_target_id is not None and receipt.target_object_id != expected_target_id)
    ):
        raise SyncConflictError(
            "Cet operation_id a déjà été utilisé avec une charge utile différente.",
            code="OPERATION_ID_REUSED",
            entity_type=expected_entity_type,
            entity_id=str(receipt.target_object_id),
            client_sync_id=receipt.client_sync_id,
            current_revision=receipt.resulting_revision,
            server_state={
                "original_operation_id": str(receipt.operation_id),
                "original_resulting_revision": receipt.resulting_revision,
            },
        )

    obj: Any = None
    if expected_entity_type == SyncEntityType.VISIT:
        obj = Visit.objects.filter(pk=receipt.target_object_id).first()
    elif expected_entity_type == SyncEntityType.OBSERVATION:
        obj = Observation.objects.filter(pk=receipt.target_object_id).first()
    elif expected_entity_type in {
        SyncEntityType.MEDIA_PHOTO,
        SyncEntityType.MEDIA_AUDIO,
        SyncEntityType.MEDIA_VIDEO,
    }:
        obj = MediaAsset.objects.filter(pk=receipt.target_object_id).first()

    return SyncResult(
        status=SyncOutcome.IDEMPOTENT_REPLAY,
        entity_type=expected_entity_type,
        entity_id=str(receipt.target_object_id),
        client_sync_id=str(receipt.client_sync_id) if receipt.client_sync_id else None,
        operation_id=str(receipt.operation_id),
        revision=receipt.resulting_revision,
        obj=obj,
        client_captured_at=receipt.client_captured_at,
        server_synced_at=receipt.server_received_at,
        clock_skew_seconds=receipt.clock_skew_seconds,
    )


def _build_client_sync_replay_result(
    *,
    entity_type: SyncEntityType,
    existing: Any,
    client_sync_id: UUID,
    operation_id: UUID | None,
    initial_receipt: SyncOperationReceipt | None,
    captured_at: datetime | None,
    skew: float | None,
) -> SyncResult:
    """Construit un SyncResult IDEMPOTENT_REPLAY en préservant la révision résultante initiale."""
    return SyncResult(
        status=SyncOutcome.IDEMPOTENT_REPLAY,
        entity_type=entity_type,
        entity_id=str(existing.id),
        client_sync_id=str(client_sync_id),
        operation_id=str(operation_id) if operation_id else None,
        revision=initial_receipt.resulting_revision if initial_receipt else 1,
        obj=existing,
        client_captured_at=initial_receipt.client_captured_at if initial_receipt else captured_at,
        server_synced_at=(
            initial_receipt.server_received_at if initial_receipt else existing.created_at
        ),
        clock_skew_seconds=initial_receipt.clock_skew_seconds if initial_receipt else skew,
    )


def _record_sync_receipt(
    *,
    operation_id: UUID | None,
    client_sync_id: UUID | None,
    entity_type: SyncEntityType,
    operation_type: SyncOperationType,
    prop: Property,
    target_object_id: UUID,
    actor: User,
    payload_sha256: str,
    expected_revision: int | None,
    resulting_revision: int,
    client_captured_at: datetime | None,
    server_received_at: datetime,
    clock_skew_seconds: float | None,
    metadata: dict[str, Any] | None = None,
) -> SyncOperationReceipt:
    return SyncOperationReceipt.objects.create(
        operation_id=operation_id or uuid4(),
        client_sync_id=client_sync_id,
        entity_type=entity_type,
        operation_type=operation_type,
        property=prop,
        target_object_id=target_object_id,
        actor=actor,
        payload_sha256=payload_sha256,
        expected_revision=expected_revision,
        resulting_revision=resulting_revision,
        client_captured_at=client_captured_at,
        server_received_at=server_received_at,
        clock_skew_seconds=clock_skew_seconds,
        metadata=metadata or {},
    )


@transaction.atomic
def sync_create_visit(
    *,
    actor: User,
    prop: Property,
    visit_code: str,
    template: InspectionTemplate,
    client_sync_id: UUID,
    operation_id: UUID | None = None,
    visit_type: str = "BSI",
    scheduled_at: datetime | None = None,
    weather_conditions: str = "",
    client_captured_at: datetime | None = None,
) -> SyncResult:
    """Crée une Visit de façon idempotente avec contrôle RBAC, client_sync_id et reçu atomique."""
    _require_conduct_visit_permission(actor, prop)

    canonical_payload = {
        "property_id": prop.id,
        "visit_code": visit_code,
        "template_id": template.id,
        "visit_type": visit_type,
        "scheduled_at": scheduled_at,
        "weather_conditions": weather_conditions,
        "client_sync_id": client_sync_id,
    }
    payload_sha256 = compute_canonical_payload_sha256(canonical_payload)

    replay = _resolve_existing_operation_receipt(
        operation_id=operation_id,
        expected_entity_type=SyncEntityType.VISIT,
        expected_operation_type=SyncOperationType.CREATE,
        expected_property_id=prop.id,
        payload_sha256=payload_sha256,
    )
    if replay is not None:
        return replay

    captured_at, server_now, skew = _validate_client_timestamp(
        client_captured_at=client_captured_at,
        entity_type=SyncEntityType.VISIT,
        client_sync_id=client_sync_id,
    )

    existing = (
        Visit.objects.select_for_update(of=("self",))
        .filter(client_sync_id=client_sync_id)
        .first()
    )
    if existing is not None:
        # Anti-IDOR strict : ne jamais révéler une visite appartenant à une autre propriété
        if existing.property_id != prop.id:
            raise SyncConflictError(
                "Collision sur l'identifiant client de synchronisation.",
                code="CLIENT_SYNC_ID_COLLISION",
                entity_type=SyncEntityType.VISIT,
                entity_id=None,
                client_sync_id=client_sync_id,
                current_revision=None,
                server_state={},
            )

        initial_receipt = (
            SyncOperationReceipt.objects.filter(
                entity_type=SyncEntityType.VISIT,
                operation_type=SyncOperationType.CREATE,
                client_sync_id=client_sync_id,
                property_id=prop.id,
            )
            .order_by("server_received_at", "created_at")
            .first()
        )
        matches_payload = (
            initial_receipt is not None and initial_receipt.payload_sha256 == payload_sha256
        ) or (
            initial_receipt is None
            and existing.visit_code == visit_code
            and existing.template_id == template.id
            and existing.visit_type == visit_type
            and existing.scheduled_at == scheduled_at
            and existing.weather_conditions == weather_conditions
        )
        if matches_payload:
            return _build_client_sync_replay_result(
                entity_type=SyncEntityType.VISIT,
                existing=existing,
                client_sync_id=client_sync_id,
                operation_id=operation_id,
                initial_receipt=initial_receipt,
                captured_at=captured_at,
                skew=skew,
            )

        raise SyncConflictError(
            "Ce client_sync_id existe déjà pour une visite avec des données divergentes.",
            code="CLIENT_SYNC_ID_COLLISION",
            entity_type=SyncEntityType.VISIT,
            entity_id=str(existing.id),
            client_sync_id=client_sync_id,
            current_revision=existing.revision,
            server_state=_visit_conflict_state(existing),
        )

    dup_code = Visit.objects.filter(property=prop, visit_code=visit_code).first()
    if dup_code is not None:
        raise SyncConflictError(
            f"Une visite portant le code {visit_code} existe déjà sur cette propriété.",
            code="VISIT_CODE_CONFLICT",
            entity_type=SyncEntityType.VISIT,
            entity_id=str(dup_code.id),
            client_sync_id=client_sync_id,
            current_revision=dup_code.revision,
            server_state=_visit_conflict_state(dup_code),
        )

    effective_op_id = operation_id or uuid4()
    visit = create_visit(
        actor=actor,
        prop=prop,
        visit_code=visit_code,
        template=template,
        visit_type=visit_type,
        scheduled_at=scheduled_at,
        weather_conditions=weather_conditions,
        client_sync_id=client_sync_id,
        _activity_source="offline_sync",
        _activity_operation_id=effective_op_id,
    )
    receipt = _record_sync_receipt(
        operation_id=effective_op_id,
        client_sync_id=client_sync_id,
        entity_type=SyncEntityType.VISIT,
        operation_type=SyncOperationType.CREATE,
        prop=prop,
        target_object_id=visit.id,
        actor=actor,
        payload_sha256=payload_sha256,
        expected_revision=None,
        resulting_revision=visit.revision,
        client_captured_at=captured_at,
        server_received_at=server_now,
        clock_skew_seconds=skew,
    )
    return SyncResult(
        status=SyncOutcome.CREATED,
        entity_type=SyncEntityType.VISIT,
        entity_id=str(visit.id),
        client_sync_id=str(client_sync_id),
        operation_id=str(receipt.operation_id),
        revision=visit.revision,
        obj=visit,
        client_captured_at=captured_at,
        server_synced_at=server_now,
        clock_skew_seconds=skew,
    )


@transaction.atomic
def sync_update_visit(
    *,
    actor: User,
    visit: Visit,
    expected_revision: int,
    operation_id: UUID | None = None,
    client_captured_at: datetime | None = None,
    **fields: Any,
) -> SyncResult:
    """Met à jour une Visit avec contrôle optimiste expected_revision, idempotence operation_id et reçu atomique."""
    _require_conduct_visit_permission(actor, visit.property)

    canonical_payload = {
        "visit_id": visit.id,
        "expected_revision": expected_revision,
        "fields": fields,
    }
    payload_sha256 = compute_canonical_payload_sha256(canonical_payload)

    replay = _resolve_existing_operation_receipt(
        operation_id=operation_id,
        expected_entity_type=SyncEntityType.VISIT,
        expected_operation_type=SyncOperationType.UPDATE,
        expected_property_id=visit.property_id,
        payload_sha256=payload_sha256,
        expected_target_id=visit.id,
    )
    if replay is not None:
        return replay

    captured_at, server_now, skew = _validate_client_timestamp(
        client_captured_at=client_captured_at,
        entity_type=SyncEntityType.VISIT,
        client_sync_id=visit.client_sync_id,
    )

    effective_op_id = operation_id or uuid4()
    updated = update_visit_content(
        actor=actor,
        visit=visit,
        expected_revision=expected_revision,
        _activity_source="offline_sync",
        _activity_operation_id=effective_op_id,
        **fields,
    )
    receipt = _record_sync_receipt(
        operation_id=effective_op_id,
        client_sync_id=updated.client_sync_id,
        entity_type=SyncEntityType.VISIT,
        operation_type=SyncOperationType.UPDATE,
        prop=updated.property,
        target_object_id=updated.id,
        actor=actor,
        payload_sha256=payload_sha256,
        expected_revision=expected_revision,
        resulting_revision=updated.revision,
        client_captured_at=captured_at,
        server_received_at=server_now,
        clock_skew_seconds=skew,
    )
    return SyncResult(
        status=SyncOutcome.UPDATED,
        entity_type=SyncEntityType.VISIT,
        entity_id=str(updated.id),
        client_sync_id=str(updated.client_sync_id) if updated.client_sync_id else None,
        operation_id=str(receipt.operation_id),
        revision=updated.revision,
        obj=updated,
        client_captured_at=captured_at,
        server_synced_at=server_now,
        clock_skew_seconds=skew,
    )


@transaction.atomic
def sync_create_observation(
    *,
    actor: User,
    prop: Property,
    client_sync_id: UUID,
    severity: str,
    operation_id: UUID | None = None,
    visit: Visit | None = None,
    visit_client_sync_id: UUID | None = None,
    inspection_point: InspectionPoint | None = None,
    component: Component | None = None,
    equipment: Equipment | None = None,
    space: Space | None = None,
    title: str = "",
    note: str = "",
    recommendation: str = "",
    internal_note: str = "",
    visibility: str = "OWNER_VISIBLE",
    client_captured_at: datetime | None = None,
) -> SyncResult:
    """
    Crée une Observation de façon idempotente (supporte le lien hors-ligne visit_client_sync_id).
    Détecte les collisions client_sync_id, conflits de point de grille et visites verrouillées.
    """
    _require_conduct_visit_permission(actor, prop)

    if visit is None and visit_client_sync_id is not None:
        visit = Visit.objects.filter(property=prop, client_sync_id=visit_client_sync_id).first()
        if visit is None:
            raise SyncConflictError(
                "Visite parente introuvable pour ce visit_client_sync_id sur cette propriété.",
                code="PARENT_VISIT_NOT_FOUND",
                entity_type=SyncEntityType.OBSERVATION,
                client_sync_id=client_sync_id,
            )

    canonical_payload = {
        "property_id": prop.id,
        "visit_id": visit.id if visit else None,
        "visit_client_sync_id": visit_client_sync_id,
        "inspection_point_id": inspection_point.id if inspection_point else None,
        "component_id": component.id if component else None,
        "equipment_id": equipment.id if equipment else None,
        "space_id": space.id if space else None,
        "severity": severity,
        "title": title,
        "note": note,
        "recommendation": recommendation,
        "internal_note": internal_note,
        "visibility": visibility,
        "client_sync_id": client_sync_id,
    }
    payload_sha256 = compute_canonical_payload_sha256(canonical_payload)

    replay = _resolve_existing_operation_receipt(
        operation_id=operation_id,
        expected_entity_type=SyncEntityType.OBSERVATION,
        expected_operation_type=SyncOperationType.CREATE,
        expected_property_id=prop.id,
        payload_sha256=payload_sha256,
    )
    if replay is not None:
        return replay

    captured_at, server_now, skew = _validate_client_timestamp(
        client_captured_at=client_captured_at,
        entity_type=SyncEntityType.OBSERVATION,
        client_sync_id=client_sync_id,
    )

    # Ordre de verrouillage anti-deadlock : Visit avant Observation
    locked_visit = None
    if visit is not None:
        locked_visit = _lock_visit_for_transition(visit)
        if locked_visit.property_id != prop.id:
            raise ValidationError("La visite sélectionnée n'appartient pas à cette propriété.")

    existing = (
        Observation.objects.select_for_update(of=("self",))
        .filter(client_sync_id=client_sync_id)
        .first()
    )
    if existing is not None:
        # Anti-IDOR strict : ne jamais révéler une observation d'une autre propriété
        if existing.property_id != prop.id:
            raise SyncConflictError(
                "Collision sur l'identifiant client de synchronisation.",
                code="CLIENT_SYNC_ID_COLLISION",
                entity_type=SyncEntityType.OBSERVATION,
                entity_id=None,
                client_sync_id=client_sync_id,
                current_revision=None,
                server_state={},
            )

        initial_receipt = (
            SyncOperationReceipt.objects.filter(
                entity_type=SyncEntityType.OBSERVATION,
                operation_type=SyncOperationType.CREATE,
                client_sync_id=client_sync_id,
                property_id=prop.id,
            )
            .order_by("server_received_at", "created_at")
            .first()
        )
        matches_payload = (
            initial_receipt is not None and initial_receipt.payload_sha256 == payload_sha256
        ) or (
            initial_receipt is None
            and existing.visit_id == (locked_visit.id if locked_visit else None)
            and existing.inspection_point_id == (inspection_point.id if inspection_point else None)
            and existing.severity == severity
            and existing.note == note
            and existing.recommendation == recommendation
            and existing.visibility == visibility
        )
        if matches_payload:
            return _build_client_sync_replay_result(
                entity_type=SyncEntityType.OBSERVATION,
                existing=existing,
                client_sync_id=client_sync_id,
                operation_id=operation_id,
                initial_receipt=initial_receipt,
                captured_at=captured_at,
                skew=skew,
            )

        raise SyncConflictError(
            "Ce client_sync_id existe déjà pour une observation avec des données divergentes.",
            code="CLIENT_SYNC_ID_COLLISION",
            entity_type=SyncEntityType.OBSERVATION,
            entity_id=str(existing.id),
            client_sync_id=client_sync_id,
            current_revision=existing.revision,
            server_state=_observation_conflict_state(existing),
        )

    if locked_visit is not None and locked_visit.status in {
        VisitStatus.VALIDATED_SHARED,
        VisitStatus.ARCHIVED,
    }:
        raise SyncConflictError(
            "Impossible de synchroniser une nouvelle observation sur une visite validée ou archivée.",
            code="LOCKED_VISIT_CONFLICT",
            entity_type=SyncEntityType.OBSERVATION,
            entity_id=str(locked_visit.id),
            client_sync_id=client_sync_id,
            current_revision=locked_visit.revision,
            server_state=_visit_conflict_state(locked_visit),
        )

    if (
        locked_visit is not None
        and inspection_point is not None
        and component is None
        and equipment is None
    ):
        grid_existing = Observation.objects.filter(
            visit=locked_visit,
            inspection_point=inspection_point,
            component__isnull=True,
            equipment__isnull=True,
        ).first()
        if grid_existing is not None:
            raise SyncConflictError(
                f"Le point de grille {inspection_point.code} possède déjà une observation pour cette visite.",
                code="GRID_POINT_CONFLICT",
                entity_type=SyncEntityType.OBSERVATION,
                entity_id=str(grid_existing.id),
                client_sync_id=client_sync_id,
                current_revision=grid_existing.revision,
                server_state=_observation_conflict_state(grid_existing),
            )

    effective_op_id = operation_id or uuid4()
    obs = create_observation(
        actor=actor,
        prop=prop,
        severity=severity,
        visit=locked_visit,
        inspection_point=inspection_point,
        component=component,
        equipment=equipment,
        space=space,
        title=title,
        note=note,
        recommendation=recommendation,
        internal_note=internal_note,
        visibility=visibility,
        observed_at=captured_at or server_now,
        client_sync_id=client_sync_id,
        _activity_source="offline_sync",
        _activity_operation_id=effective_op_id,
    )
    receipt = _record_sync_receipt(
        operation_id=effective_op_id,
        client_sync_id=client_sync_id,
        entity_type=SyncEntityType.OBSERVATION,
        operation_type=SyncOperationType.CREATE,
        prop=prop,
        target_object_id=obs.id,
        actor=actor,
        payload_sha256=payload_sha256,
        expected_revision=None,
        resulting_revision=obs.revision,
        client_captured_at=captured_at,
        server_received_at=server_now,
        clock_skew_seconds=skew,
    )
    return SyncResult(
        status=SyncOutcome.CREATED,
        entity_type=SyncEntityType.OBSERVATION,
        entity_id=str(obs.id),
        client_sync_id=str(client_sync_id),
        operation_id=str(receipt.operation_id),
        revision=obs.revision,
        obj=obs,
        client_captured_at=captured_at,
        server_synced_at=server_now,
        clock_skew_seconds=skew,
    )


@transaction.atomic
def sync_update_observation(
    *,
    actor: User,
    observation: Observation,
    expected_revision: int,
    operation_id: UUID | None = None,
    client_captured_at: datetime | None = None,
    **fields: Any,
) -> SyncResult:
    """Met à jour une Observation avec contrôle optimiste expected_revision et idempotence operation_id."""
    _require_conduct_visit_permission(actor, observation.property)

    canonical_payload = {
        "observation_id": observation.id,
        "expected_revision": expected_revision,
        "fields": fields,
    }
    payload_sha256 = compute_canonical_payload_sha256(canonical_payload)

    replay = _resolve_existing_operation_receipt(
        operation_id=operation_id,
        expected_entity_type=SyncEntityType.OBSERVATION,
        expected_operation_type=SyncOperationType.UPDATE,
        expected_property_id=observation.property_id,
        payload_sha256=payload_sha256,
        expected_target_id=observation.id,
    )
    if replay is not None:
        return replay

    captured_at, server_now, skew = _validate_client_timestamp(
        client_captured_at=client_captured_at,
        entity_type=SyncEntityType.OBSERVATION,
        client_sync_id=observation.client_sync_id,
    )

    effective_op_id = operation_id or uuid4()
    updated = update_observation(
        actor=actor,
        observation=observation,
        expected_revision=expected_revision,
        _activity_source="offline_sync",
        _activity_operation_id=effective_op_id,
        **fields,
    )
    receipt = _record_sync_receipt(
        operation_id=effective_op_id,
        client_sync_id=updated.client_sync_id,
        entity_type=SyncEntityType.OBSERVATION,
        operation_type=SyncOperationType.UPDATE,
        prop=updated.property,
        target_object_id=updated.id,
        actor=actor,
        payload_sha256=payload_sha256,
        expected_revision=expected_revision,
        resulting_revision=updated.revision,
        client_captured_at=captured_at,
        server_received_at=server_now,
        clock_skew_seconds=skew,
    )
    return SyncResult(
        status=SyncOutcome.UPDATED,
        entity_type=SyncEntityType.OBSERVATION,
        entity_id=str(updated.id),
        client_sync_id=str(updated.client_sync_id) if updated.client_sync_id else None,
        operation_id=str(receipt.operation_id),
        revision=updated.revision,
        obj=updated,
        client_captured_at=captured_at,
        server_synced_at=server_now,
        clock_skew_seconds=skew,
    )


def sync_visit_batch(
    *,
    actor: User,
    prop: Property,
    operations: list[dict[str, Any]],
) -> SyncBatchResult:
    """
    Exécute séquentiellement un lot d'opérations hors-ligne où chaque opération est atomique
    individuellement (reprise sûre après coupure réseau sans doublon).
    - Les conflits métier (SyncConflictError) sont restitués par item sans écrasement silencieux.
    - PermissionDenied et les pannes système/réseau se propagent immédiatement.
    """
    _require_conduct_visit_permission(actor, prop)
    results: list[SyncResult] = []

    for raw_op in operations:
        op = dict(raw_op)
        entity_type = SyncEntityType(op.pop("entity_type"))
        action = str(op.pop("action")).upper()
        op_id = op.get("operation_id")
        c_sync_id = op.get("client_sync_id")
        conflict_target: models.Model = prop

        try:
            if entity_type == SyncEntityType.VISIT and action == SyncOperationType.CREATE:
                res = sync_create_visit(actor=actor, prop=prop, **op)
            elif entity_type == SyncEntityType.VISIT and action == SyncOperationType.UPDATE:
                target_visit: Visit = op.pop("visit")
                if target_visit.property_id != prop.id:
                    raise PermissionDenied("La visite ciblée n'appartient pas à cette propriété.")
                conflict_target = target_visit
                res = sync_update_visit(actor=actor, visit=target_visit, **op)
            elif entity_type == SyncEntityType.OBSERVATION and action == SyncOperationType.CREATE:
                res = sync_create_observation(actor=actor, prop=prop, **op)
            elif entity_type == SyncEntityType.OBSERVATION and action == SyncOperationType.UPDATE:
                target_obs: Observation = op.pop("observation")
                if target_obs.property_id != prop.id:
                    raise PermissionDenied("L'observation ciblée n'appartient pas à cette propriété.")
                conflict_target = target_obs
                res = sync_update_observation(actor=actor, observation=target_obs, **op)
            else:
                raise ValidationError(
                    f"Opération de lot non prise en charge dans ce cycle : {entity_type}/{action}."
                )
        except SyncConflictError as exc:
            # Le savepoint de l'opération en conflit a déjà été annulé (aucune mutation partielle).
            # On journalise le conflit strictement en INTERNAL_ONLY sans aucune donnée inter-propriété.
            with transaction.atomic():
                record_activity(
                    prop=prop,
                    actor=actor,
                    event_type=ActivityEventType.SYNC_CONFLICT_DETECTED,
                    target_object=conflict_target,
                    summary=f"Conflit de synchronisation détecté ({exc.conflict_code}) sur {entity_type}.",
                    visibility=VisibilityLevel.INTERNAL_ONLY,
                    payload={
                        "conflict_code": exc.conflict_code,
                        "entity_type": str(entity_type),
                        "operation_id": str(op_id) if op_id else None,
                        "expected_revision": exc.expected_revision,
                        "current_revision": (
                            exc.current_revision if exc.entity_id is not None else None
                        ),
                    },
                )
            res = SyncResult(
                status=SyncOutcome.CONFLICT,
                entity_type=entity_type,
                entity_id=exc.entity_id,
                client_sync_id=exc.client_sync_id or (str(c_sync_id) if c_sync_id else None),
                operation_id=str(op_id) if op_id else None,
                conflict_code=exc.conflict_code,
                expected_revision=exc.expected_revision,
                current_revision=exc.current_revision,
                server_state=exc.server_state,
            )

        results.append(res)

    return SyncBatchResult(results=results)
