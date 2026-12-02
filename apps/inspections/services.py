"""Services du référentiel d'inspection (seed des 23 points + 13 modules et sélection dynamique)."""

from datetime import datetime
from uuid import UUID

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q, QuerySet
from django.utils import timezone

from apps.accounts.models import User
from apps.accounts.policies import PERM_CONDUCT_VISIT, has_property_permission
from apps.core.models import VisibilityLevel
from apps.inspections.models import (
    ImplementationWave,
    InspectionPoint,
    InspectionPointSection,
    InspectionTemplate,
    Observation,
    ObservationSeverity,
    Visit,
    VisitStatus,
    VisitType,
)
from apps.properties.catalog import PROPERTY_FEATURES_CATALOG
from apps.properties.models import Component, ComponentCategory, Equipment, Property, Space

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
    Point d'entrée service pour créer une visite en statut PLANNED (3.2A).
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
    Garantit le contrôle RBAC (PERM_CONDUCT_VISIT) et tous les invariants applicatifs
    inter-propriété / inter-version de grille (contournables par bulk_create/update/SQL brut).
    """
    _require_conduct_visit_permission(actor, prop)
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


# --- Squelettes minimaux RED pour le sous-cycle 3.2B (Workflow de visite) ---
# Aucune règle métier de transition, verrouillage ni calcul de complétude n'est encore implémentée.


def start_visit(*, actor: User, visit: Visit, visited_at: datetime | None = None) -> Visit:
    """Stub RED 3.2B : transition PLANNED -> IN_PROGRESS non implémentée."""
    return visit


def submit_visit_for_review(*, actor: User, visit: Visit) -> Visit:
    """Stub RED 3.2B : transition IN_PROGRESS -> TO_REVIEW non implémentée."""
    return visit


def return_visit_to_progress(*, actor: User, visit: Visit, reason: str = "") -> Visit:
    """Stub RED 3.2B : transition TO_REVIEW -> IN_PROGRESS non implémentée."""
    return visit


def validate_and_publish_visit(*, actor: User, visit: Visit, reason: str = "") -> Visit:
    """Stub RED 3.2B : transition TO_REVIEW -> VALIDATED_SHARED non implémentée."""
    return visit


def archive_visit(*, actor: User, visit: Visit, reason: str = "") -> Visit:
    """Stub RED 3.2B : transition vers ARCHIVED non implémentée."""
    return visit


def reopen_visit_for_correction(*, actor: User, visit: Visit, reason: str = "") -> Visit:
    """Stub RED 3.2B : réouverture tracée VALIDATED_SHARED -> TO_REVIEW non implémentée."""
    return visit


def update_visit_content(*, actor: User, visit: Visit, **fields) -> Visit:
    """Stub RED 3.2B : mise à jour naïve sans verrouillage post-publication."""
    for key, value in fields.items():
        setattr(visit, key, value)
    visit.save()
    return visit


def update_observation(*, actor: User, observation: Observation, **fields) -> Observation:
    """Stub RED 3.2B : mise à jour naïve sans verrouillage post-publication."""
    for key, value in fields.items():
        setattr(observation, key, value)
    observation.save()
    return observation


def compute_visit_completeness(visit: Visit) -> dict:
    """Stub RED 3.2B : bilan de complétude non encore calculé sur la grille active."""
    return {}


def get_visit_transition_history(visit: Visit) -> list[dict]:
    """Stub RED 3.2B : historisation des transitions non encore implémentée."""
    return []
