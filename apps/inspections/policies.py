"""Politiques d'accès et projections sécurisées pour Visit et Observation (sans compter sur defer())."""

from uuid import UUID

from django.core.exceptions import PermissionDenied
from django.db.models import QuerySet
from django.shortcuts import get_object_or_404

from apps.accounts.models import User
from apps.accounts.policies import (
    can_view_internal_notes,
    get_membership,
    is_artefact_admin,
)
from apps.core.models import RoleCode, VisibilityLevel
from apps.inspections.models import Observation, ObservationSeverity, Visit, VisitStatus
from apps.properties.models import Property

OWNER_VISIBLE_LEVELS = (VisibilityLevel.OWNER_VISIBLE, VisibilityLevel.CONTRACTOR_SHARED)


def visit_queryset_for_user(user: User, prop: Property) -> QuerySet[Visit]:
    """
    Filtre les visites d'une propriété selon le rôle :
    - Admin / Intendant habilité : toutes les visites de la propriété.
    - Propriétaire / Occupant : uniquement les visites publiées (VALIDATED_SHARED ou ARCHIVED
      avec published_to_owner_at non NULL — l'archivage ne publie jamais rétroactivement).
    - Fournisseur / Non habilité : aucune visite.
    """
    if not user.is_authenticated or not user.is_active:
        return Visit.objects.none()

    base_qs = Visit.objects.select_related("property", "template", "inspector").filter(property=prop)

    if is_artefact_admin(user):
        return base_qs

    membership = get_membership(user, prop)
    if membership is None or membership.role.code == RoleCode.CONTRACTOR:
        return Visit.objects.none()

    if can_view_internal_notes(user, prop):
        return base_qs

    return base_qs.filter(
        status__in=[VisitStatus.VALIDATED_SHARED, VisitStatus.ARCHIVED],
        published_to_owner_at__isnull=False,
    )


def get_authorized_visit_or_403(user: User, visit_id: UUID | str) -> Visit:
    """Résout une visite par UUID et lève PermissionDenied (403) si l'accès direct est interdit."""
    if not user.is_authenticated or not user.is_active:
        raise PermissionDenied("Authentification requise.")
    visit = get_object_or_404(Visit.objects.select_related("property", "template"), pk=visit_id)
    if not visit_queryset_for_user(user, visit.property).filter(pk=visit.pk).exists():
        raise PermissionDenied("Accès refusé à cette visite.")
    return visit


def observation_queryset_for_user(user: User, visit: Visit) -> QuerySet[Observation]:
    """Retourne uniquement les observations autorisées d'une visite donnée."""
    if not user.is_authenticated or not user.is_active:
        return Observation.objects.none()

    if not visit_queryset_for_user(user, visit.property).filter(pk=visit.pk).exists():
        return Observation.objects.none()

    base_qs = Observation.objects.select_related(
        "property", "visit", "inspection_point", "component", "equipment", "space", "author"
    ).filter(visit=visit)

    if can_view_internal_notes(user, visit.property):
        return base_qs

    return base_qs.filter(visibility__in=OWNER_VISIBLE_LEVELS)


def get_authorized_observation_or_403(user: User, observation_id: UUID | str) -> Observation:
    """Résout une observation par UUID et vérifie l'autorisation côté serveur (anti-IDOR)."""
    if not user.is_authenticated or not user.is_active:
        raise PermissionDenied("Authentification requise.")

    obs = get_object_or_404(
        Observation.objects.select_related("property", "visit", "inspection_point"),
        pk=observation_id,
    )

    if obs.visit_id is not None:
        if not observation_queryset_for_user(user, obs.visit).filter(pk=obs.pk).exists():
            raise PermissionDenied("Accès refusé à cette observation.")
        return obs

    # Observation ponctuelle hors visite
    if is_artefact_admin(user) or can_view_internal_notes(user, obs.property):
        return obs

    membership = get_membership(user, obs.property)
    if membership is None or membership.role.code == RoleCode.CONTRACTOR:
        raise PermissionDenied("Accès refusé à cette observation.")
    if obs.visibility not in OWNER_VISIBLE_LEVELS:
        raise PermissionDenied("Cette observation est strictement interne.")
    return obs


def serialize_visit_for_user(user: User, visit: Visit) -> dict:
    """
    Projection explicite par liste blanche (allow-list) selon le rôle.
    Ne repose jamais sur defer() : la clé internal_notes est physiquement absente pour tout non-intendant.
    """
    authorized_visit = get_authorized_visit_or_403(user, visit.id)
    visible_observations = observation_queryset_for_user(user, authorized_visit)
    uninspected_count = visible_observations.filter(
        severity=ObservationSeverity.NOT_INSPECTED
    ).count()

    payload: dict = {
        "id": str(authorized_visit.id),
        "visit_code": authorized_visit.visit_code,
        "property_id": str(authorized_visit.property_id),
        "template_id": str(authorized_visit.template_id),
        "visit_type": authorized_visit.visit_type,
        "status": authorized_visit.status,
        "scheduled_at": authorized_visit.scheduled_at,
        "visited_at": authorized_visit.visited_at,
        "weather_conditions": authorized_visit.weather_conditions,
        "positive_highlights": authorized_visit.positive_highlights,
        "owner_summary": authorized_visit.owner_summary,
        "next_visit_recommendation": authorized_visit.next_visit_recommendation,
        "published_to_owner_at": authorized_visit.published_to_owner_at,
        "uninspected_points_count": uninspected_count,
        "has_uninspected_points": uninspected_count > 0,
    }
    if can_view_internal_notes(user, authorized_visit.property):
        payload["internal_notes"] = authorized_visit.internal_notes
    return payload


def serialize_observation_for_user(user: User, obs: Observation) -> dict:
    """
    Projection explicite par liste blanche (allow-list) d'une observation selon le rôle.
    La clé internal_note est physiquement absente pour tout non-intendant.
    """
    authorized_obs = get_authorized_observation_or_403(user, obs.id)
    payload: dict = {
        "id": str(authorized_obs.id),
        "property_id": str(authorized_obs.property_id),
        "visit_id": str(authorized_obs.visit_id) if authorized_obs.visit_id else None,
        "inspection_point_id": (
            str(authorized_obs.inspection_point_id) if authorized_obs.inspection_point_id else None
        ),
        "severity": authorized_obs.severity,
        "title": authorized_obs.title,
        "note": authorized_obs.note,
        "recommendation": authorized_obs.recommendation,
        "visibility": authorized_obs.visibility,
        "observed_at": authorized_obs.observed_at,
    }
    if can_view_internal_notes(user, authorized_obs.property):
        payload["internal_note"] = authorized_obs.internal_note
    return payload


def get_visit_internal_notes_for_user(user: User, visit: Visit) -> str:
    """Accesseur direct protégé aux notes internes d'une visite (intendant / admin uniquement)."""
    if not can_view_internal_notes(user, visit.property):
        raise PermissionDenied("Les notes internes d'une visite sont strictement confidentielles.")
    return visit.internal_notes


def get_observation_internal_note_for_user(user: User, obs: Observation) -> str:
    """Accesseur direct protégé à la note interne d'une observation (intendant / admin uniquement)."""
    if not can_view_internal_notes(user, obs.property):
        raise PermissionDenied("Les notes internes d'une observation sont strictement confidentielles.")
    return obs.internal_note
