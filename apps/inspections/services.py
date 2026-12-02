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
    Observation,
    ObservationSeverity,
    Visit,
    VisitPublishedSnapshot,
    VisitStatus,
    VisitStatusTransition,
    VisitType,
)
from apps.properties.catalog import PROPERTY_FEATURES_CATALOG
from apps.properties.models import Component, ComponentCategory, Equipment, Property, Space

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
) -> Visit:
    """
    Point d'entrée service pour créer une visite en statut PLANNED.
    Garantit le contrôle RBAC serveur (PERM_CONDUCT_VISIT) avant persistance.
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
) -> Observation:
    """
    Point d'entrée service obligatoire pour créer une observation (grille ou ponctuelle).
    Garantit le contrôle RBAC (PERM_CONDUCT_VISIT), le verrouillage post-publication
    et tous les invariants applicatifs inter-propriété / inter-version de grille.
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

    locked.status = VisitStatus.TO_REVIEW
    locked.revision += 1
    locked._save_from_workflow_transition(update_fields=["status", "revision", "updated_at"])
    _record_visit_transition(
        visit=locked,
        from_status=VisitStatus.IN_PROGRESS,
        to_status=VisitStatus.TO_REVIEW,
        actor=actor,
        visit_revision=locked.revision,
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
    - Enregistre la transition dans VisitStatusTransition dans la même transaction.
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

    last_snapshot = locked.published_snapshots.order_by("-version_number").first()
    previous_metadata: dict[str, Any] = {
        "published_version_number": last_snapshot.version_number if last_snapshot else 0,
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
    )
    return locked


@transaction.atomic
def archive_visit(*, actor: User, visit: Visit, reason: str = "") -> Visit:
    """
    Archivage contrôlé vers ARCHIVED (PERM_VALIDATE_VISIT obligatoire).
    - Ne modifie jamais published_to_owner_at (n'équivaut jamais à une publication).
    - Interdit pendant une correction en cours (TO_REVIEW déjà publiée) : revalidation requise.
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

    previous_status = locked.status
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
    )
    return locked


@transaction.atomic
def update_visit_content(*, actor: User, visit: Visit, **fields) -> Visit:
    """
    Met à jour les champs métier éditables d'une visite en cours (PLANNED, IN_PROGRESS, TO_REVIEW).
    Refuse toute écriture sur une visite VALIDATED_SHARED ou ARCHIVED ainsi que les champs protégés.
    """
    _require_conduct_visit_permission(actor, visit.property)
    invalid_fields = set(fields.keys()) - ALLOWED_VISIT_CONTENT_FIELDS
    if invalid_fields:
        raise ValidationError(
            f"Champs non modifiables via update_visit_content : {', '.join(sorted(invalid_fields))}"
        )
    if "internal_notes" in fields and not can_view_internal_notes(actor, visit.property):
        raise PermissionDenied("Accès refusé aux notes internes de la visite.")

    locked = _lock_visit_for_transition(visit)
    if locked.status in {VisitStatus.VALIDATED_SHARED, VisitStatus.ARCHIVED}:
        raise ValidationError(
            "Une visite validée ou archivée ne peut pas être modifiée sans réouverture contrôlée."
        )

    for key, value in fields.items():
        setattr(locked, key, value)
    locked.full_clean()
    locked.save()
    return locked


@transaction.atomic
def update_observation(*, actor: User, observation: Observation, **fields) -> Observation:
    """
    Met à jour les champs éditables d'une observation lorsque sa visite n'est pas verrouillée.
    """
    _require_conduct_visit_permission(actor, observation.property)
    invalid_fields = set(fields.keys()) - ALLOWED_OBSERVATION_EDIT_FIELDS
    if invalid_fields:
        raise ValidationError(
            f"Champs non modifiables via update_observation : {', '.join(sorted(invalid_fields))}"
        )
    if "internal_note" in fields and not can_view_internal_notes(actor, observation.property):
        raise PermissionDenied("Accès refusé à la note interne de l'observation.")

    locked_obs = (
        Observation.objects.select_for_update(of=("self",))
        .select_related("visit", "property")
        .get(pk=observation.pk)
    )
    if locked_obs.visit_id is not None and locked_obs.visit.status in {
        VisitStatus.VALIDATED_SHARED,
        VisitStatus.ARCHIVED,
    }:
        raise ValidationError(
            "Impossible de modifier une observation rattachée à une visite validée ou archivée."
        )

    for key, value in fields.items():
        setattr(locked_obs, key, value)
    locked_obs.full_clean()
    locked_obs.save()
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
