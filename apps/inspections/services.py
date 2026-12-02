"""Services du moteur d'inspections terrain (référentiel, visites, workflow, snapshots et complétude)."""

from datetime import datetime
from typing import Any
from uuid import UUID

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import F, Q, QuerySet
from django.utils import timezone

from apps.accounts.models import User
from apps.accounts.policies import (
    PERM_CONDUCT_VISIT,
    PERM_VALIDATE_VISIT,
    can_view_internal_notes,
    has_property_permission,
)
from apps.core.models import VisibilityLevel
from apps.inspections.models import (
    ImplementationWave,
    InspectionPoint,
    InspectionPointSection,
    InspectionTemplate,
    MediaAsset,
    MediaUploadStatus,
    Observation,
    ObservationSeverity,
    SyncConflictError,
    SyncEntityType,
    Visit,
    VisitPublishedSnapshot,
    VisitStatus,
    VisitStatusTransition,
    VisitType,
)
from apps.properties.catalog import PROPERTY_FEATURES_CATALOG
from apps.properties.models import Component, ComponentCategory, Equipment, Property, Space
from apps.timeline.models import ActivityEventType
from apps.timeline.services import record_activity

OWNER_SHAREABLE_VISIBILITIES = (VisibilityLevel.OWNER_VISIBLE, VisibilityLevel.CONTRACTOR_SHARED)

ALLOWED_VISIT_CONTENT_FIELDS = frozenset(
    {
        "scheduled_at",
        "visited_at",
        "weather_conditions",
        "positive_highlights",
        "owner_summary",
        "next_visit_recommendation",
        "internal_notes",
        "visit_type",
    }
)

ALLOWED_OBSERVATION_EDIT_FIELDS = frozenset(
    {
        "severity",
        "title",
        "note",
        "recommendation",
        "internal_note",
        "visibility",
        "component",
        "equipment",
        "space",
        "observed_at",
    }
)

INSPECTED_SEVERITIES = frozenset(
    {
        ObservationSeverity.RAS,
        ObservationSeverity.INDICE,
        ObservationSeverity.DEFECT,
        ObservationSeverity.SAFETY,
    }
)

# Les 23 points du Noyau issus fidèlement de la fiche « Artefact — Capture Terrain & Photos »
ARTEFACT_CORE_POINTS: tuple[tuple[str, str, str, str], ...] = (
    ("C01", "Changements & 4 façades", "Météo, évolution depuis dernière visite, aspect général 4 côtés", ""),
    ("C02", "Drainage du terrain", "Pente du sol vers l'extérieur, rejet gouttières loin fondation", ComponentCategory.DRAINAGE),
    ("C03", "Revêtement & solins", "Parement, calfeutrage, soffites, solins (fissures, pourriture, rongeurs)", ComponentCategory.SIDING),
    ("C04", "Portes & fenêtres", "Étanchéité extérieure, vitrages, coupe-froid", ComponentCategory.WINDOWS_DOORS),
    ("C05", "Balcons & galeries", "Pieux, poteaux, marches, garde-corps extérieurs", ComponentCategory.BALCONY_DECK),
    ("C06", "Arbres & végétation", "Proximité avec toiture, fils électriques, racines", ""),
    ("C07", "Revêtement de toit", "Bardeaux/tôle, solins, évents, cheminée (du sol ou échelle)", ComponentCategory.ROOFING),
    ("C08", "Gouttières & descentes", "Propreté, fixation, accumulation glace/neige", ComponentCategory.DRAINAGE),
    ("C09", "Isolation & ventilation entretoit", "Traces d'eau, condensation, vermine, état laine/cellulose", ComponentCategory.INSULATION),
    ("C10", "Fondation & fissures", "Fissures visibles, lézardes, efflorescence", ComponentCategory.FOUNDATION),
    ("C11", "Sous-sol / Humidité", "Infiltration, odeurs de moisi, dépôts orangés (ocre)", ComponentCategory.FOUNDATION),
    ("C12", "Pompe puisard", "Pompe de puisard, clapet antiretour fonctionnel", ComponentCategory.PLUMBING_LINES),
    ("C13", "Indices de mouvement", "Portes qui frottent, planchers penchés, modifications maison", ComponentCategory.STRUCTURE),
    ("C14", "Robinet principal", "Localisé, étiqueté, manipulable facilement", ComponentCategory.PLUMBING_LINES),
    ("C15", "Chauffe-eau", "Âge de fabrication, corrosion, soupape, bac de rétention", ComponentCategory.PLUMBING_LINES),
    ("C16", "Fuites & renvois", "Sous éviers, toilettes, raccords, siphons secs", ComponentCategory.PLUMBING_LINES),
    ("C17", "Panneau électrique", "Examen visuel SANS ouvrir, surchauffe, rallonges bricolées", ComponentCategory.ELECTRICAL_DISTRIBUTION),
    ("C18", "Prises DDFT & extérieures", "Prises près des éviers et à l'extérieur fonctionnelles", ComponentCategory.ELECTRICAL_DISTRIBUTION),
    ("C19", "Chauffage principal", "Type, âge, entretien annuel, propreté filtres", ""),
    ("C20", "Ventilation / VRC", "Hotte cuisine, ventilateurs salle de bain, filtres échangeur d'air", ComponentCategory.INSULATION),
    ("C21", "Plafonds & joints eau", "Taches d'eau, pourtour bains/douches, état silicone", ComponentCategory.PLUMBING_LINES),
    ("C22", "Escaliers intérieurs", "Marches stables, rampes et garde-corps solides", ComponentCategory.STRUCTURE),
    ("C23", "Avertisseurs fumée / CO", "Test sonore, date d'expiration, extincteur présent", ""),
)


@transaction.atomic
def seed_artec_standard_template() -> InspectionTemplate:
    """
    Crée ou met à jour de façon idempotente la grille ARTEFACT_STANDARD v1 :
    - 23 points CORE actifs (C01-C23)
    - 13 modules D01-D13 versionnés (6 MVP_WAVE_1 actifs + 7 WAVE_2_PLANNED documentés).
    """
    template, _ = InspectionTemplate.objects.update_or_create(
        code="ARTEFACT_STANDARD",
        version=1,
        defaults={
            "name": "Grille Artefact Standard (BSI & Entretien)",
            "description": (
                "Référentiel terrain Artefact : 23 points du Noyau obligatoire (C01-C23) "
                "et 13 modules conditionnels (6 actifs Vague 1 MVP + 7 documentés Vague 2)."
            ),
            "is_default": True,
            "is_active": True,
        },
    )

    for idx, (code, title, guidance, comp_cat) in enumerate(ARTEFACT_CORE_POINTS, start=1):
        InspectionPoint.objects.update_or_create(
            template=template,
            code=code,
            defaults={
                "section": InspectionPointSection.CORE,
                "activation_feature_code": "",
                "title": title,
                "guidance": guidance,
                "default_component_category": comp_cat,
                "sort_order": idx,
                "implementation_wave": ImplementationWave.MVP_WAVE_1,
                "is_active": True,
            },
        )

    for offset, feature in enumerate(PROPERTY_FEATURES_CATALOG, start=101):
        is_mvp = feature.wave == ImplementationWave.MVP_WAVE_1
        InspectionPoint.objects.update_or_create(
            template=template,
            code=feature.code,
            defaults={
                "section": InspectionPointSection.MODULE,
                "activation_feature_code": feature.code,
                "title": feature.label,
                "guidance": feature.guidance,
                "default_component_category": "",
                "sort_order": offset,
                "implementation_wave": feature.wave,
                "is_active": is_mvp,
            },
        )

    return template


def active_points_for_property(
    *, template: InspectionTemplate, prop: Property
) -> QuerySet[InspectionPoint]:
    """
    Retourne les points applicables lors d'une visite sur cette propriété :
    - Tous les points CORE actifs du modèle
    - Uniquement les points MODULE actifs dont le code figure dans prop.active_feature_codes.
    """
    active_codes = list(prop.active_feature_codes or [])
    return (
        InspectionPoint.objects.filter(template=template, is_active=True)
        .filter(
            Q(section=InspectionPointSection.CORE)
            | Q(
                section=InspectionPointSection.MODULE,
                activation_feature_code__in=active_codes,
            )
        )
        .order_by("sort_order", "code")
    )


def _require_conduct_visit_permission(actor: User, prop: Property) -> None:
    if not has_property_permission(actor, prop, PERM_CONDUCT_VISIT):
        raise PermissionDenied("Vous n'avez pas la permission de conduire une visite sur cette propriété.")


def _require_validate_visit_permission(actor: User, prop: Property) -> None:
    if not has_property_permission(actor, prop, PERM_VALIDATE_VISIT):
        raise PermissionDenied(
            "Vous n'avez pas la permission de valider, rouvrir ou archiver une visite sur cette propriété."
        )


def _lock_visit_for_transition(visit: Visit) -> Visit:
    """Verrouille la ligne inspections_visit en base (SELECT ... FOR UPDATE OF inspections_visit)."""
    return (
        Visit.objects.select_for_update(of=("self",))
        .select_related("property", "template")
        .get(pk=visit.pk)
    )


def _record_visit_transition(
    *,
    visit: Visit,
    from_status: str,
    to_status: str,
    actor: User,
    visit_revision: int,
    reason: str = "",
    metadata: dict[str, Any] | None = None,
    transitioned_at: datetime | None = None,
) -> VisitStatusTransition:
    """Enregistre une entrée immuable dans VisitStatusTransition (jamais de notes internes)."""
    return VisitStatusTransition.objects.create(
        visit=visit,
        from_status=from_status,
        to_status=to_status,
        actor=actor,
        reason=reason,
        visit_revision=visit_revision,
        metadata=metadata or {},
        transitioned_at=transitioned_at or timezone.now(),
    )


def compute_visit_completeness(visit: Visit) -> dict[str, Any]:
    """
    Calcule le bilan de complétude d'une visite à partir des points actifs de sa version de grille.
    Distingue explicitement :
    1) Points inspectés (RAS / INDICE / DEFECT / SAFETY),
    2) Points explicitement déclarés NOT_INSPECTED,
    3) Points actifs sans aucune observation enregistrée (sans jamais créer d'observations artificielles).
    """
    active_points = list(active_points_for_property(template=visit.template, prop=visit.property))
    active_ids = [point.id for point in active_points]

    severities_by_point: dict[UUID, set[str]] = {}
    for point_id, severity in (
        Observation.objects.filter(visit=visit, inspection_point_id__in=active_ids)
        .values_list("inspection_point_id", "severity")
    ):
        severities_by_point.setdefault(point_id, set()).add(severity)

    inspected_codes: list[str] = []
    explicitly_not_inspected_codes: list[str] = []
    unrecorded_point_codes: list[str] = []

    for point in active_points:
        point_severities = severities_by_point.get(point.id)
        if not point_severities:
            unrecorded_point_codes.append(point.code)
        elif point_severities & INSPECTED_SEVERITIES:
            inspected_codes.append(point.code)
        else:
            explicitly_not_inspected_codes.append(point.code)

    uninspected_count = len(explicitly_not_inspected_codes)
    unrecorded_count = len(unrecorded_point_codes)
    incomplete_count = uninspected_count + unrecorded_count

    return {
        "template_id": str(visit.template_id),
        "template_code": visit.template.code,
        "template_version": visit.template.version,
        "expected_points_count": len(active_points),
        "inspected_points_count": len(inspected_codes),
        "uninspected_points_count": uninspected_count,
        "unrecorded_points_count": unrecorded_count,
        "incomplete_points_count": incomplete_count,
        "is_complete": incomplete_count == 0,
        "has_uninspected_points": incomplete_count > 0,
        "explicitly_not_inspected_codes": explicitly_not_inspected_codes,
        "unrecorded_point_codes": unrecorded_point_codes,
    }


def _build_published_media_assets_payload(visit: Visit) -> list[dict[str, Any]]:
    """
    Construit la liste allow-list figée des médias explicitement partageables d'une visite :
    - Uniquement UPLOADED_VERIFIED + OWNER_VISIBLE / CONTRACTOR_SHARED.
    - Conserve les UUID stables et l'ordre déterministe.
    - Exclut strictement toute clé ou chemin interne de stockage (original_storage_key,
      storage_backend, dérivés, reference_code).
    """
    shareable_media = (
        MediaAsset.objects.select_related("capture", "capture__inspection_point")
        .filter(
            property_id=visit.property_id,
            capture__visit=visit,
            upload_status=MediaUploadStatus.UPLOADED_VERIFIED,
            visibility__in=OWNER_SHAREABLE_VISIBILITIES,
        )
        .order_by("capture__client_captured_at", "capture__created_at", "sort_order", "created_at", "id")
    )
    items: list[dict[str, Any]] = []
    for asset in shareable_media:
        items.append(
            {
                "id": str(asset.id),
                "capture_id": str(asset.capture_id),
                "property_id": str(asset.property_id),
                "visit_id": str(visit.id),
                "inspection_point_id": (
                    str(asset.capture.inspection_point_id)
                    if asset.capture.inspection_point_id
                    else None
                ),
                "inspection_point_code": (
                    asset.capture.inspection_point.code
                    if asset.capture.inspection_point_id
                    else None
                ),
                "observation_id": (
                    str(asset.capture.observation_id) if asset.capture.observation_id else None
                ),
                "media_kind": asset.media_kind,
                "mime_type": asset.mime_type,
                "file_size_bytes": asset.file_size_bytes,
                "sort_order": asset.sort_order,
                "visibility": asset.visibility,
                "duration_ms": asset.duration_ms,
                "width": asset.width,
                "height": asset.height,
                "client_captured_at": (
                    asset.client_captured_at.isoformat() if asset.client_captured_at else None
                ),
            }
        )
    return items


def _build_published_visit_payload(visit: Visit, completeness: dict[str, Any]) -> dict[str, Any]:
    """Construit la projection allow-list autonome d'une visite publiée (zéro note interne)."""
    return {
        "id": str(visit.id),
        "visit_code": visit.visit_code,
        "property_id": str(visit.property_id),
        "template_id": str(visit.template_id),
        "template_code": visit.template.code,
        "template_version": visit.template.version,
        "visit_type": visit.visit_type,
        "scheduled_at": visit.scheduled_at.isoformat() if visit.scheduled_at else None,
        "visited_at": visit.visited_at.isoformat() if visit.visited_at else None,
        "weather_conditions": visit.weather_conditions,
        "positive_highlights": visit.positive_highlights,
        "owner_summary": visit.owner_summary,
        "next_visit_recommendation": visit.next_visit_recommendation,
        "published_to_owner_at": (
            visit.published_to_owner_at.isoformat() if visit.published_to_owner_at else None
        ),
        "completeness": completeness,
        "media_assets_payload": _build_published_media_assets_payload(visit),
    }


def _build_published_observations_payload(visit: Visit) -> list[dict[str, Any]]:
    """
    Construit la liste ordonnée et autonome des observations partageables d'une visite.
    Préserve les UUID stables et l'ordre déterministe (ordre grille puis chronologique),
    exclut strictement internal_note et toute observation INTERNAL_ONLY.
    """
    shareable_observations = (
        Observation.objects.select_related("inspection_point")
        .filter(visit=visit, visibility__in=OWNER_SHAREABLE_VISIBILITIES)
        .order_by(
            F("inspection_point__sort_order").asc(nulls_last=True),
            "observed_at",
            "created_at",
            "id",
        )
    )
    items: list[dict[str, Any]] = []
    for obs in shareable_observations:
        items.append(
            {
                "id": str(obs.id),
                "property_id": str(obs.property_id),
                "visit_id": str(obs.visit_id),
                "inspection_point_id": str(obs.inspection_point_id) if obs.inspection_point_id else None,
                "inspection_point_code": obs.inspection_point.code if obs.inspection_point_id else None,
                "component_id": str(obs.component_id) if obs.component_id else None,
                "equipment_id": str(obs.equipment_id) if obs.equipment_id else None,
                "space_id": str(obs.space_id) if obs.space_id else None,
                "severity": obs.severity,
                "title": obs.title,
                "note": obs.note,
                "recommendation": obs.recommendation,
                "visibility": obs.visibility,
                "observed_at": obs.observed_at.isoformat() if obs.observed_at else None,
            }
        )
    return items


def _activity_source_payload(source: str, operation_id: UUID | None) -> dict[str, Any]:
    """Construit les métadonnées techniques d'origine pour ActivityLog (sans donnée métier sensible)."""
    data: dict[str, Any] = {"source": source}
    if operation_id is not None:
        data["operation_id"] = str(operation_id)
    return data


@transaction.atomic
def create_visit(
    *,
    actor: User,
    prop: Property,
    visit_code: str,
    template: InspectionTemplate,
    visit_type: str = VisitType.BSI,
    scheduled_at: datetime | None = None,
    weather_conditions: str = "",
    client_sync_id: UUID | None = None,
    _activity_source: str = "web",
    _activity_operation_id: UUID | None = None,
) -> Visit:
    """
    Point d'entrée service pour créer une visite en statut PLANNED.
    Garantit le contrôle RBAC serveur (PERM_CONDUCT_VISIT) et journalise VISIT_CREATED
    dans la même transaction atomique (INTERNAL_ONLY).
    """
    _require_conduct_visit_permission(actor, prop)
    visit = Visit(
        visit_code=visit_code,
        property=prop,
        template=template,
        inspector=actor,
        visit_type=visit_type,
        status=VisitStatus.PLANNED,
        scheduled_at=scheduled_at,
        weather_conditions=weather_conditions,
        client_sync_id=client_sync_id,
    )
    visit.full_clean()
    visit.save()
    record_activity(
        prop=prop,
        actor=actor,
        event_type=ActivityEventType.VISIT_CREATED,
        target_object=visit,
        summary=f"Visite {visit.visit_code} planifiée.",
        visibility=VisibilityLevel.INTERNAL_ONLY,
        payload={
            "visit_code": visit.visit_code,
            "visit_type": visit.visit_type,
            "revision": visit.revision,
            **_activity_source_payload(_activity_source, _activity_operation_id),
        },
    )
    return visit


@transaction.atomic
def create_observation(
    *,
    actor: User,
    prop: Property,
    severity: str = ObservationSeverity.NOT_INSPECTED,
    visit: Visit | None = None,
    inspection_point: InspectionPoint | None = None,
    component: Component | None = None,
    equipment: Equipment | None = None,
    space: Space | None = None,
    title: str = "",
    note: str = "",
    recommendation: str = "",
    internal_note: str = "",
    visibility: str = VisibilityLevel.OWNER_VISIBLE,
    observed_at: datetime | None = None,
    client_sync_id: UUID | None = None,
    _activity_source: str = "web",
    _activity_operation_id: UUID | None = None,
) -> Observation:
    """
    Point d'entrée service obligatoire pour créer une observation (grille ou ponctuelle).
    Garantit le contrôle RBAC (PERM_CONDUCT_VISIT), le verrouillage post-publication,
    les invariants inter-propriété / inter-version et la journalisation atomique ActivityLog.
    Toute observation rattachée à une visite est journalisée INTERNAL_ONLY (zéro fuite pré-validation).
    """
    _require_conduct_visit_permission(actor, prop)
    if visit is not None:
        locked_visit = _lock_visit_for_transition(visit)
        if locked_visit.status in {VisitStatus.VALIDATED_SHARED, VisitStatus.ARCHIVED}:
            raise ValidationError(
                "Impossible d'ajouter une observation sur une visite validée ou archivée."
            )
        visit = locked_visit

    obs = Observation(
        property=prop,
        visit=visit,
        inspection_point=inspection_point,
        component=component,
        equipment=equipment,
        space=space,
        severity=severity,
        title=title,
        note=note,
        recommendation=recommendation,
        internal_note=internal_note,
        visibility=visibility,
        observed_at=observed_at or timezone.now(),
        author=actor,
        client_sync_id=client_sync_id,
    )
    obs.full_clean()
    obs.save()

    point_code = obs.inspection_point.code if obs.inspection_point_id else None
    log_visibility = (
        VisibilityLevel.INTERNAL_ONLY if obs.visit_id is not None else obs.visibility
    )
    summary = (
        f"Observation enregistrée ({point_code}) [{obs.severity}]."
        if point_code
        else f"Observation ponctuelle enregistrée [{obs.severity}]."
    )
    record_activity(
        prop=prop,
        actor=actor,
        event_type=ActivityEventType.OBSERVATION_RECORDED,
        target_object=obs,
        summary=summary,
        visibility=log_visibility,
        payload={
            "visit_id": str(obs.visit_id) if obs.visit_id else None,
            "inspection_point_code": point_code,
            "severity": obs.severity,
            "revision": obs.revision,
            **_activity_source_payload(_activity_source, _activity_operation_id),
        },
    )
    return obs


@transaction.atomic
def start_visit(*, actor: User, visit: Visit, visited_at: datetime | None = None) -> Visit:
    """Transition contrôlée PLANNED -> IN_PROGRESS (PERM_CONDUCT_VISIT)."""
    _require_conduct_visit_permission(actor, visit.property)
    locked = _lock_visit_for_transition(visit)
    if locked.status != VisitStatus.PLANNED:
        raise ValidationError(
            f"Impossible de démarrer une visite depuis le statut {locked.status}."
        )

    now = timezone.now()
    locked.status = VisitStatus.IN_PROGRESS
    locked.visited_at = visited_at or locked.visited_at or now
    locked.revision += 1
    locked._save_from_workflow_transition(
        update_fields=["status", "visited_at", "revision", "updated_at"]
    )
    _record_visit_transition(
        visit=locked,
        from_status=VisitStatus.PLANNED,
        to_status=VisitStatus.IN_PROGRESS,
        actor=actor,
        visit_revision=locked.revision,
        transitioned_at=now,
    )
    record_activity(
        prop=locked.property,
        actor=actor,
        event_type=ActivityEventType.VISIT_STARTED,
        target_object=locked,
        summary=f"Visite {locked.visit_code} démarrée.",
        visibility=VisibilityLevel.INTERNAL_ONLY,
        payload={
            "visit_code": locked.visit_code,
            "from_status": VisitStatus.PLANNED,
            "to_status": VisitStatus.IN_PROGRESS,
            "revision": locked.revision,
        },
        occurred_at=now,
    )
    return locked


@transaction.atomic
def submit_visit_for_review(*, actor: User, visit: Visit) -> Visit:
    """Transition contrôlée IN_PROGRESS -> TO_REVIEW (PERM_CONDUCT_VISIT, sans partage)."""
    _require_conduct_visit_permission(actor, visit.property)
    locked = _lock_visit_for_transition(visit)
    if locked.status != VisitStatus.IN_PROGRESS:
        raise ValidationError(
            f"Impossible de soumettre à relecture une visite depuis le statut {locked.status}."
        )

    now = timezone.now()
    locked.status = VisitStatus.TO_REVIEW
    locked.revision += 1
    locked._save_from_workflow_transition(update_fields=["status", "revision", "updated_at"])
    _record_visit_transition(
        visit=locked,
        from_status=VisitStatus.IN_PROGRESS,
        to_status=VisitStatus.TO_REVIEW,
        actor=actor,
        visit_revision=locked.revision,
        transitioned_at=now,
    )
    record_activity(
        prop=locked.property,
        actor=actor,
        event_type=ActivityEventType.VISIT_SUBMITTED_FOR_REVIEW,
        target_object=locked,
        summary=f"Visite {locked.visit_code} soumise à relecture.",
        visibility=VisibilityLevel.INTERNAL_ONLY,
        payload={
            "visit_code": locked.visit_code,
            "from_status": VisitStatus.IN_PROGRESS,
            "to_status": VisitStatus.TO_REVIEW,
            "revision": locked.revision,
        },
        occurred_at=now,
    )
    return locked


@transaction.atomic
def return_visit_to_progress(*, actor: User, visit: Visit, reason: str = "") -> Visit:
    """
    Transition contrôlée TO_REVIEW -> IN_PROGRESS avant première publication uniquement.
    Interdite sur une visite déjà publiée rouverte pour correction.
    """
    _require_conduct_visit_permission(actor, visit.property)
    locked = _lock_visit_for_transition(visit)
    if locked.status != VisitStatus.TO_REVIEW:
        raise ValidationError(
            f"Impossible de renvoyer en cours une visite depuis le statut {locked.status}."
        )
    if locked.published_to_owner_at is not None or locked.published_snapshots.exists():
        raise ValidationError(
            "Une visite déjà publiée en cours de correction ne peut pas retourner en statut IN_PROGRESS."
        )

    now = timezone.now()
    locked.status = VisitStatus.IN_PROGRESS
    locked.revision += 1
    locked._save_from_workflow_transition(update_fields=["status", "revision", "updated_at"])
    _record_visit_transition(
        visit=locked,
        from_status=VisitStatus.TO_REVIEW,
        to_status=VisitStatus.IN_PROGRESS,
        actor=actor,
        reason=(reason or "").strip(),
        visit_revision=locked.revision,
        transitioned_at=now,
    )
    record_activity(
        prop=locked.property,
        actor=actor,
        event_type=ActivityEventType.VISIT_RETURNED_TO_PROGRESS,
        target_object=locked,
        summary=f"Visite {locked.visit_code} renvoyée en saisie terrain.",
        visibility=VisibilityLevel.INTERNAL_ONLY,
        payload={
            "visit_code": locked.visit_code,
            "from_status": VisitStatus.TO_REVIEW,
            "to_status": VisitStatus.IN_PROGRESS,
            "revision": locked.revision,
        },
        occurred_at=now,
    )
    return locked


@transaction.atomic
def validate_and_publish_visit(*, actor: User, visit: Visit, reason: str = "") -> Visit:
    """
    Transition atomique TO_REVIEW -> VALIDATED_SHARED (PERM_VALIDATE_VISIT obligatoire).
    - Verrouille la ligne Visit avec SELECT ... FOR UPDATE (anti-double validation concurrente).
    - Calcule et fige le bilan de complétude à 3 états sans créer d'observations artificielles.
    - Conserve published_to_owner_at inchangé lors des revalidations après correction.
    - Crée un VisitPublishedSnapshot immuable autonome (allow-list sans aucune note interne).
    - Enregistre VisitStatusTransition ET ActivityLog (VISIT_VALIDATED, OWNER_VISIBLE)
      dans la même transaction atomique.
    """
    _require_validate_visit_permission(actor, visit.property)
    locked = _lock_visit_for_transition(visit)
    if locked.status != VisitStatus.TO_REVIEW:
        raise ValidationError(
            f"Impossible de valider une visite depuis le statut {locked.status} (TO_REVIEW requis)."
        )

    now = timezone.now()
    clean_reason = (reason or "").strip()
    completeness = compute_visit_completeness(locked)
    first_published_at = locked.published_to_owner_at or now

    locked.status = VisitStatus.VALIDATED_SHARED
    locked.published_to_owner_at = first_published_at
    locked.validated_by = actor
    locked.validated_at = now
    locked.completeness_snapshot = completeness
    locked.revision += 1
    locked._save_from_workflow_transition(
        update_fields=[
            "status",
            "published_to_owner_at",
            "validated_by",
            "validated_at",
            "completeness_snapshot",
            "revision",
            "updated_at",
        ]
    )

    last_version = (
        locked.published_snapshots.order_by("-version_number")
        .values_list("version_number", flat=True)
        .first()
        or 0
    )
    next_version = last_version + 1

    VisitPublishedSnapshot.objects.create(
        visit=locked,
        version_number=next_version,
        visit_revision=locked.revision,
        published_by=actor,
        published_at=now,
        reason=clean_reason,
        visit_payload=_build_published_visit_payload(locked, completeness),
        observations_payload=_build_published_observations_payload(locked),
    )

    _record_visit_transition(
        visit=locked,
        from_status=VisitStatus.TO_REVIEW,
        to_status=VisitStatus.VALIDATED_SHARED,
        actor=actor,
        reason=clean_reason,
        visit_revision=locked.revision,
        metadata={
            "published_version_number": next_version,
            "is_complete": completeness["is_complete"],
            "expected_points_count": completeness["expected_points_count"],
            "uninspected_points_count": completeness["uninspected_points_count"],
            "unrecorded_points_count": completeness["unrecorded_points_count"],
        },
        transitioned_at=now,
    )

    is_revalidation = next_version > 1
    record_activity(
        prop=locked.property,
        actor=actor,
        event_type=ActivityEventType.VISIT_VALIDATED,
        target_object=locked,
        summary=(
            f"Visite {locked.visit_code} revalidée et partagée (v{next_version})."
            if is_revalidation
            else f"Visite {locked.visit_code} validée et partagée (v{next_version})."
        ),
        visibility=VisibilityLevel.OWNER_VISIBLE,
        payload={
            "visit_code": locked.visit_code,
            "visit_type": locked.visit_type,
            "published_version": next_version,
            "revision": locked.revision,
            "is_complete": completeness["is_complete"],
            "expected_points_count": completeness["expected_points_count"],
            "uninspected_points_count": completeness["uninspected_points_count"],
            "unrecorded_points_count": completeness["unrecorded_points_count"],
            "is_revalidation": is_revalidation,
        },
        occurred_at=now,
    )
    return locked


@transaction.atomic
def reopen_visit_for_correction(*, actor: User, visit: Visit, reason: str = "") -> Visit:
    """
    Réouverture contrôlée VALIDATED_SHARED -> TO_REVIEW (PERM_VALIDATE_VISIT + motif obligatoire).
    Conserve published_to_owner_at et le dernier VisitPublishedSnapshot intacts pour que
    le propriétaire conserve un accès continu à la dernière version publiée pendant la correction.
    """
    _require_validate_visit_permission(actor, visit.property)
    clean_reason = (reason or "").strip()
    if not clean_reason:
        raise ValidationError("Un motif de réouverture est obligatoire pour corriger une visite publiée.")

    locked = _lock_visit_for_transition(visit)
    if locked.status != VisitStatus.VALIDATED_SHARED:
        raise ValidationError(
            f"Impossible de rouvrir pour correction une visite en statut {locked.status}."
        )

    now = timezone.now()
    last_snapshot = locked.published_snapshots.order_by("-version_number").first()
    published_version = last_snapshot.version_number if last_snapshot else 0
    previous_metadata: dict[str, Any] = {
        "published_version_number": published_version,
        "previous_owner_summary": (
            last_snapshot.visit_payload.get("owner_summary", "")
            if last_snapshot
            else locked.owner_summary
        ),
        "previous_positive_highlights": (
            last_snapshot.visit_payload.get("positive_highlights", "")
            if last_snapshot
            else locked.positive_highlights
        ),
    }

    locked.status = VisitStatus.TO_REVIEW
    locked.revision += 1
    locked._save_from_workflow_transition(update_fields=["status", "revision", "updated_at"])
    _record_visit_transition(
        visit=locked,
        from_status=VisitStatus.VALIDATED_SHARED,
        to_status=VisitStatus.TO_REVIEW,
        actor=actor,
        reason=clean_reason,
        visit_revision=locked.revision,
        metadata=previous_metadata,
        transitioned_at=now,
    )
    record_activity(
        prop=locked.property,
        actor=actor,
        event_type=ActivityEventType.VISIT_REOPENED_FOR_CORRECTION,
        target_object=locked,
        summary=f"Visite {locked.visit_code} rouverte pour correction.",
        visibility=VisibilityLevel.INTERNAL_ONLY,
        payload={
            "visit_code": locked.visit_code,
            "from_status": VisitStatus.VALIDATED_SHARED,
            "to_status": VisitStatus.TO_REVIEW,
            "revision": locked.revision,
            "published_version": published_version,
        },
        occurred_at=now,
    )
    return locked


@transaction.atomic
def archive_visit(*, actor: User, visit: Visit, reason: str = "") -> Visit:
    """
    Archivage contrôlé vers ARCHIVED (PERM_VALIDATE_VISIT obligatoire).
    - Ne modifie jamais published_to_owner_at (n'équivaut jamais à une publication).
    - Interdit pendant une correction en cours (TO_REVIEW déjà publiée) : revalidation requise.
    - Journalise VISIT_ARCHIVED en OWNER_VISIBLE uniquement si déjà publiée, sinon INTERNAL_ONLY.
    """
    _require_validate_visit_permission(actor, visit.property)
    locked = _lock_visit_for_transition(visit)
    if locked.status == VisitStatus.ARCHIVED:
        raise ValidationError("Cette visite est déjà archivée.")
    if locked.status == VisitStatus.TO_REVIEW and (
        locked.published_to_owner_at is not None or locked.published_snapshots.exists()
    ):
        raise ValidationError(
            "Impossible d'archiver une visite publiée en cours de correction avant sa revalidation."
        )

    now = timezone.now()
    previous_status = locked.status
    was_published = locked.published_to_owner_at is not None
    locked.status = VisitStatus.ARCHIVED
    locked.revision += 1
    locked._save_from_workflow_transition(update_fields=["status", "revision", "updated_at"])
    _record_visit_transition(
        visit=locked,
        from_status=previous_status,
        to_status=VisitStatus.ARCHIVED,
        actor=actor,
        reason=(reason or "").strip(),
        visit_revision=locked.revision,
        transitioned_at=now,
    )
    record_activity(
        prop=locked.property,
        actor=actor,
        event_type=ActivityEventType.VISIT_ARCHIVED,
        target_object=locked,
        summary=f"Visite {locked.visit_code} archivée.",
        visibility=(
            VisibilityLevel.OWNER_VISIBLE if was_published else VisibilityLevel.INTERNAL_ONLY
        ),
        payload={
            "visit_code": locked.visit_code,
            "from_status": previous_status,
            "to_status": VisitStatus.ARCHIVED,
            "revision": locked.revision,
            "was_published": was_published,
        },
        occurred_at=now,
    )
    return locked


def _visit_conflict_state(visit: Visit) -> dict[str, Any]:
    """État serveur non confidentiel retourné dans un conflit structuré sur Visit."""
    return {
        "id": str(visit.id),
        "visit_code": visit.visit_code,
        "status": visit.status,
        "revision": visit.revision,
        "owner_summary": visit.owner_summary,
        "weather_conditions": visit.weather_conditions,
        "updated_at": visit.updated_at.isoformat() if visit.updated_at else None,
    }


def _observation_conflict_state(obs: Observation) -> dict[str, Any]:
    """État serveur non confidentiel retourné dans un conflit structuré sur Observation."""
    return {
        "id": str(obs.id),
        "visit_id": str(obs.visit_id) if obs.visit_id else None,
        "inspection_point_id": str(obs.inspection_point_id) if obs.inspection_point_id else None,
        "severity": obs.severity,
        "title": obs.title,
        "note": obs.note,
        "visibility": obs.visibility,
        "revision": obs.revision,
        "updated_at": obs.updated_at.isoformat() if obs.updated_at else None,
    }


@transaction.atomic
def update_visit_content(
    *,
    actor: User,
    visit: Visit,
    expected_revision: int,
    _activity_source: str = "web",
    _activity_operation_id: UUID | None = None,
    **fields,
) -> Visit:
    """
    Met à jour les champs métier éditables d'une visite en cours (PLANNED, IN_PROGRESS, TO_REVIEW).
    Exige expected_revision, incrémente revision sous verrou SELECT ... FOR UPDATE et journalise
    VISIT_UPDATED (INTERNAL_ONLY, noms de champs seuls) dans la même transaction atomique.
    """
    _require_conduct_visit_permission(actor, visit.property)
    if not isinstance(expected_revision, int) or expected_revision < 1:
        raise ValidationError("expected_revision doit être un entier supérieur ou égal à 1.")

    invalid_fields = set(fields.keys()) - ALLOWED_VISIT_CONTENT_FIELDS
    if invalid_fields:
        raise ValidationError(
            f"Champs non modifiables via update_visit_content : {', '.join(sorted(invalid_fields))}"
        )
    if "internal_notes" in fields and not can_view_internal_notes(actor, visit.property):
        raise PermissionDenied("Accès refusé aux notes internes de la visite.")

    locked = _lock_visit_for_transition(visit)
    if locked.status in {VisitStatus.VALIDATED_SHARED, VisitStatus.ARCHIVED}:
        raise SyncConflictError(
            "Une visite validée ou archivée ne peut pas être modifiée sans réouverture contrôlée.",
            code="LOCKED_VISIT_CONFLICT",
            entity_type=SyncEntityType.VISIT,
            entity_id=str(locked.id),
            client_sync_id=locked.client_sync_id,
            expected_revision=expected_revision,
            current_revision=locked.revision,
            server_state=_visit_conflict_state(locked),
        )
    if locked.revision != expected_revision:
        raise SyncConflictError(
            f"Conflit de révision sur la visite {locked.visit_code} "
            f"(attendue : {expected_revision}, serveur : {locked.revision}).",
            code="REVISION_CONFLICT",
            entity_type=SyncEntityType.VISIT,
            entity_id=str(locked.id),
            client_sync_id=locked.client_sync_id,
            expected_revision=expected_revision,
            current_revision=locked.revision,
            server_state=_visit_conflict_state(locked),
        )

    for key, value in fields.items():
        setattr(locked, key, value)
    locked.revision += 1
    locked.full_clean()
    locked.save()
    record_activity(
        prop=locked.property,
        actor=actor,
        event_type=ActivityEventType.VISIT_UPDATED,
        target_object=locked,
        summary=f"Visite {locked.visit_code} mise à jour (rév. {locked.revision}).",
        visibility=VisibilityLevel.INTERNAL_ONLY,
        payload={
            "visit_code": locked.visit_code,
            "revision": locked.revision,
            "updated_fields": sorted(fields.keys()),
            **_activity_source_payload(_activity_source, _activity_operation_id),
        },
    )
    return locked


@transaction.atomic
def update_observation(
    *,
    actor: User,
    observation: Observation,
    expected_revision: int,
    _activity_source: str = "web",
    _activity_operation_id: UUID | None = None,
    **fields,
) -> Observation:
    """
    Met à jour les champs éditables d'une observation lorsque sa visite n'est pas verrouillée.
    Exige expected_revision, verrouille Visit puis Observation (ordre anti-deadlock),
    incrémente revision et journalise OBSERVATION_UPDATED dans la même transaction atomique.
    """
    _require_conduct_visit_permission(actor, observation.property)
    if not isinstance(expected_revision, int) or expected_revision < 1:
        raise ValidationError("expected_revision doit être un entier supérieur ou égal à 1.")

    invalid_fields = set(fields.keys()) - ALLOWED_OBSERVATION_EDIT_FIELDS
    if invalid_fields:
        raise ValidationError(
            f"Champs non modifiables via update_observation : {', '.join(sorted(invalid_fields))}"
        )
    if "internal_note" in fields and not can_view_internal_notes(actor, observation.property):
        raise PermissionDenied("Accès refusé à la note interne de l'observation.")

    # Ordre de verrouillage cohérent anti-deadlock : Visit avant Observation
    visit_id = (
        Observation.objects.filter(pk=observation.pk).values_list("visit_id", flat=True).first()
    )
    locked_visit = None
    if visit_id is not None:
        locked_visit = (
            Visit.objects.select_for_update(of=("self",)).get(pk=visit_id)
        )

    locked_obs = (
        Observation.objects.select_for_update(of=("self",))
        .select_related("visit", "property", "inspection_point")
        .get(pk=observation.pk)
    )
    if locked_visit is not None and locked_visit.status in {
        VisitStatus.VALIDATED_SHARED,
        VisitStatus.ARCHIVED,
    }:
        raise SyncConflictError(
            "Impossible de modifier une observation rattachée à une visite validée ou archivée.",
            code="LOCKED_VISIT_CONFLICT",
            entity_type=SyncEntityType.OBSERVATION,
            entity_id=str(locked_obs.id),
            client_sync_id=locked_obs.client_sync_id,
            expected_revision=expected_revision,
            current_revision=locked_obs.revision,
            server_state=_observation_conflict_state(locked_obs),
        )
    if locked_obs.revision != expected_revision:
        raise SyncConflictError(
            f"Conflit de révision sur l'observation {locked_obs.id} "
            f"(attendue : {expected_revision}, serveur : {locked_obs.revision}).",
            code="REVISION_CONFLICT",
            entity_type=SyncEntityType.OBSERVATION,
            entity_id=str(locked_obs.id),
            client_sync_id=locked_obs.client_sync_id,
            expected_revision=expected_revision,
            current_revision=locked_obs.revision,
            server_state=_observation_conflict_state(locked_obs),
        )

    for key, value in fields.items():
        setattr(locked_obs, key, value)
    locked_obs.revision += 1
    locked_obs.full_clean()
    locked_obs.save()

    point_code = locked_obs.inspection_point.code if locked_obs.inspection_point_id else None
    log_visibility = (
        VisibilityLevel.INTERNAL_ONLY if locked_obs.visit_id is not None else locked_obs.visibility
    )
    summary = (
        f"Observation mise à jour ({point_code}) [rév. {locked_obs.revision}]."
        if point_code
        else f"Observation ponctuelle mise à jour [rév. {locked_obs.revision}]."
    )
    record_activity(
        prop=locked_obs.property,
        actor=actor,
        event_type=ActivityEventType.OBSERVATION_UPDATED,
        target_object=locked_obs,
        summary=summary,
        visibility=log_visibility,
        payload={
            "visit_id": str(locked_obs.visit_id) if locked_obs.visit_id else None,
            "inspection_point_code": point_code,
            "severity": locked_obs.severity,
            "revision": locked_obs.revision,
            "updated_fields": sorted(fields.keys()),
            **_activity_source_payload(_activity_source, _activity_operation_id),
        },
    )
    return locked_obs


def get_visit_transition_history(visit: Visit) -> list[dict[str, Any]]:
    """Retourne l'historique chronologique immuable des transitions d'une visite."""
    transitions = VisitStatusTransition.objects.filter(visit=visit).order_by(
        "transitioned_at", "created_at"
    )
    return [
        {
            "id": str(item.id),
            "from_status": item.from_status,
            "to_status": item.to_status,
            "actor_id": item.actor_id,
            "reason": item.reason,
            "visit_revision": item.visit_revision,
            "metadata": item.metadata,
            "transitioned_at": item.transitioned_at,
        }
        for item in transitions
    ]


def get_visit_published_versions(visit: Visit) -> list[dict[str, Any]]:
    """Retourne la liste ordonnée des snapshots immuables publiés pour une visite."""
    snapshots = VisitPublishedSnapshot.objects.filter(visit=visit).order_by("version_number")
    return [
        {
            "id": str(snap.id),
            "version_number": snap.version_number,
            "visit_revision": snap.visit_revision,
            "published_by_id": snap.published_by_id,
            "published_at": snap.published_at,
            "reason": snap.reason,
            "visit_payload": snap.visit_payload,
            "observations_payload": snap.observations_payload,
        }
        for snap in snapshots
    ]


def get_default_inspection_template() -> InspectionTemplate | None:
    """Retourne le modèle de grille actif par défaut (ou le plus récent modèle actif)."""
    return (
        InspectionTemplate.objects.filter(is_active=True, is_default=True)
        .order_by("-version")
        .first()
        or InspectionTemplate.objects.filter(is_active=True).order_by("-version").first()
    )


def generate_next_visit_code(prop: Property) -> str:
    """Génère un code visite séquentiel lisible et unique sur la propriété (ex. V-0001)."""
    existing_codes = set(
        Visit.objects.filter(property=prop).values_list("visit_code", flat=True)
    )
    seq = len(existing_codes) + 1
    while f"V-{seq:04d}" in existing_codes:
        seq += 1
    return f"V-{seq:04d}"


@transaction.atomic
def create_and_optionally_start_visit(
    *,
    actor: User,
    prop: Property,
    template: InspectionTemplate,
    visit_type: str = VisitType.BSI,
    visit_code: str = "",
    scheduled_at: datetime | None = None,
    weather_conditions: str = "",
    start_immediately: bool = False,
) -> Visit:
    """
    Crée une visite via create_visit() et, si demandé, la démarre immédiatement via start_visit()
    dans une transaction atomique. Ne modifie jamais Property.status (ONBOARDING -> ACTIVE
    demeure strictement réservé à la validation/publication).
    """
    resolved_code = (visit_code or "").strip() or generate_next_visit_code(prop)
    visit = create_visit(
        actor=actor,
        prop=prop,
        visit_code=resolved_code,
        template=template,
        visit_type=visit_type,
        scheduled_at=scheduled_at,
        weather_conditions=(weather_conditions or "").strip(),
    )
    if start_immediately:
        visit = start_visit(actor=actor, visit=visit)
    return visit


@transaction.atomic
def save_grid_point_observation(
    *,
    actor: User,
    visit: Visit,
    inspection_point: InspectionPoint,
    severity: str,
    expected_revision: int | None = None,
    quick_mode: bool = False,
    space: Space | None = None,
    note: str = "",
    recommendation: str = "",
    internal_note: str = "",
    visibility: str = VisibilityLevel.OWNER_VISIBLE,
) -> tuple[Observation, bool]:
    """
    Crée ou met à jour l'observation d'un point de grille BSI de façon atomique et sûre :
    - Ordre de verrouillage anti-deadlock : Visit puis Observation.
    - Bloque toute mutation sur visite VALIDATED_SHARED / ARCHIVED (LOCKED_VISIT_CONFLICT).
    - Prévient les doubles soumissions identiques sans expected_revision à la création.
    - Exige expected_revision cohérent sur modification (REVISION_CONFLICT sans écrasement).
    - En quick_mode=True sur une observation existante, met à jour uniquement severity
      sans effacer note, recommendation, internal_note ni visibility.
    """
    _require_conduct_visit_permission(actor, visit.property)
    locked_visit = _lock_visit_for_transition(visit)
    if locked_visit.status in {VisitStatus.VALIDATED_SHARED, VisitStatus.ARCHIVED}:
        raise SyncConflictError(
            "Impossible de saisir ou modifier une observation sur une visite validée ou archivée.",
            code="LOCKED_VISIT_CONFLICT",
            entity_type=SyncEntityType.VISIT,
            entity_id=str(locked_visit.id),
            current_revision=locked_visit.revision,
            server_state=_visit_conflict_state(locked_visit),
        )

    existing = (
        Observation.objects.select_for_update(of=("self",))
        .filter(
            visit=locked_visit,
            inspection_point=inspection_point,
            component__isnull=True,
            equipment__isnull=True,
        )
        .first()
    )

    if existing is None:
        if expected_revision is not None:
            raise SyncConflictError(
                "L'observation attendue n'existe pas sur ce point de grille.",
                code="REVISION_CONFLICT",
                entity_type=SyncEntityType.OBSERVATION,
                expected_revision=expected_revision,
                current_revision=None,
                server_state={},
            )
        obs = create_observation(
            actor=actor,
            prop=locked_visit.property,
            visit=locked_visit,
            inspection_point=inspection_point,
            space=space,
            severity=severity,
            note=note,
            recommendation=recommendation,
            internal_note=internal_note,
            visibility=visibility,
        )
        return obs, True

    if expected_revision is None:
        # Tolère uniquement un double-clic identique lors de la création initiale (zéro doublon)
        same_payload = (
            existing.severity == severity
            and (
                quick_mode
                or (
                    existing.space_id == (space.id if space is not None else None)
                    and existing.note == note
                    and existing.recommendation == recommendation
                    and existing.internal_note == internal_note
                    and existing.visibility == visibility
                )
            )
        )
        if same_payload:
            return existing, False
        raise SyncConflictError(
            "Ce point a déjà été enregistré depuis un autre écran. Rechargez la version actuelle avant de modifier.",
            code="REVISION_CONFLICT",
            entity_type=SyncEntityType.OBSERVATION,
            entity_id=str(existing.id),
            client_sync_id=existing.client_sync_id,
            expected_revision=None,
            current_revision=existing.revision,
            server_state=_observation_conflict_state(existing),
        )

    update_fields: dict[str, Any] = {"severity": severity}
    if not quick_mode:
        update_fields.update(
            {
                "space": space,
                "note": note,
                "recommendation": recommendation,
                "internal_note": internal_note,
                "visibility": visibility,
            }
        )
    elif space is not None:
        update_fields["space"] = space

    updated = update_observation(
        actor=actor,
        observation=existing,
        expected_revision=expected_revision,
        **update_fields,
    )
    return updated, False


def get_previous_visit_observations_by_point(
    *,
    visit: Visit,
    include_internal_notes: bool = False,
) -> dict[str, dict[str, Any]]:
    """
    Retourne les observations de grille de la dernière visite validée/archivée antérieure
    sur la MÊME propriété, indexées par code de point (C01..C23 / D01..D13).
    - Strictement cloisonné par visit.property_id.
    - N'inclut jamais aucune visite brouillon (PLANNED / IN_PROGRESS / TO_REVIEW).
    - Marqué explicitement is_historical_reference=True pour ne jamais se confondre avec l'état courant.
    """
    prev_qs = Visit.objects.filter(
        property_id=visit.property_id,
        status__in=[VisitStatus.VALIDATED_SHARED, VisitStatus.ARCHIVED],
    ).exclude(pk=visit.pk)
    if visit.visited_at is not None:
        prev_qs = prev_qs.filter(
            Q(visited_at__isnull=True) | Q(visited_at__lte=visit.visited_at)
        )
    previous_visit = prev_qs.order_by("-visited_at", "-published_to_owner_at", "-created_at").first()
    if previous_visit is None:
        return {}

    severity_labels = dict(ObservationSeverity.choices)
    observations = (
        Observation.objects.select_related("inspection_point", "space")
        .filter(
            property_id=visit.property_id,
            visit=previous_visit,
            inspection_point__isnull=False,
        )
        .order_by("inspection_point__sort_order", "created_at")
    )

    result: dict[str, dict[str, Any]] = {}
    for obs in observations:
        code = obs.inspection_point.code
        if code in result:
            continue
        entry: dict[str, Any] = {
            "is_historical_reference": True,
            "previous_visit_id": str(previous_visit.id),
            "previous_visit_code": previous_visit.visit_code,
            "previous_visited_at": previous_visit.visited_at or previous_visit.published_to_owner_at,
            "severity": obs.severity,
            "severity_display": severity_labels.get(obs.severity, obs.severity),
            "note": obs.note,
            "recommendation": obs.recommendation,
            "space_name": obs.space.name if obs.space_id else "",
        }
        if include_internal_notes:
            entry["internal_note"] = obs.internal_note
        result[code] = entry
    return result
