"""Politiques d'accès et projections sécurisées pour Visit et Observation (sans compter sur defer())."""

from datetime import datetime
from typing import Any
from uuid import UUID

from django.core.exceptions import PermissionDenied
from django.db.models import Exists, F, OuterRef, Q, QuerySet
from django.shortcuts import get_object_or_404
from django.utils.dateparse import parse_datetime

from apps.accounts.models import User
from apps.accounts.policies import (
    can_view_internal_notes,
    get_membership,
    is_artefact_admin,
)
from apps.core.models import RoleCode, VisibilityLevel
from apps.inspections.models import (
    Observation,
    Visit,
    VisitPublishedSnapshot,
    VisitStatus,
)
from apps.inspections.services import compute_visit_completeness
from apps.properties.models import Property

OWNER_VISIBLE_LEVELS = (VisibilityLevel.OWNER_VISIBLE, VisibilityLevel.CONTRACTOR_SHARED)


def _parse_iso_dt(value: str | datetime | None) -> datetime | None:
    if value is None or isinstance(value, datetime):
        return value
    return parse_datetime(value)


def latest_published_snapshot(visit: Visit) -> VisitPublishedSnapshot | None:
    """Retourne le dernier snapshot immuable publié d'une visite, s'il existe."""
    return visit.published_snapshots.order_by("-version_number").first()


def _deserialize_snapshot_observation(item: dict[str, Any]) -> dict[str, Any]:
    """Reconstitue une observation partageable uniquement depuis le snapshot figé."""
    return {
        "id": item["id"],
        "property_id": item["property_id"],
        "visit_id": item["visit_id"],
        "inspection_point_id": item.get("inspection_point_id"),
        "inspection_point_code": item.get("inspection_point_code"),
        "component_id": item.get("component_id"),
        "equipment_id": item.get("equipment_id"),
        "space_id": item.get("space_id"),
        "severity": item["severity"],
        "title": item["title"],
        "note": item["note"],
        "recommendation": item["recommendation"],
        "visibility": item["visibility"],
        "observed_at": _parse_iso_dt(item.get("observed_at")),
    }


def visit_queryset_for_user(user: User, prop: Property) -> QuerySet[Visit]:
    """
    Filtre les visites d'une propriété selon le rôle :
    - Admin / Intendant habilité : toutes les visites de la propriété.
    - Propriétaire / Occupant :
      * VALIDATED_SHARED ou ARCHIVED avec published_to_owner_at non NULL (jamais d'archive non publiée),
      * TO_REVIEW avec published_to_owner_at non NULL ET un VisitPublishedSnapshot existant
        (continuité d'accès sur la dernière version publiée pendant une correction interne).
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

    has_published_snapshot = Exists(
        VisitPublishedSnapshot.objects.filter(visit_id=OuterRef("pk"))
    )
    return base_qs.filter(
        Q(
            status__in=[VisitStatus.VALIDATED_SHARED, VisitStatus.ARCHIVED],
            published_to_owner_at__isnull=False,
        )
        | (
            Q(
                status=VisitStatus.TO_REVIEW,
                published_to_owner_at__isnull=False,
            )
            & has_published_snapshot
        )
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
    """
    Retourne uniquement les observations autorisées d'une visite donnée.
    Note : pour un propriétaire pendant une correction (TO_REVIEW avec snapshot), les nouvelles
    observations brouillon sont exclues ; les vues propriétaire doivent toutefois utiliser
    serialize_visit_observations_for_user() / serialize_observation_for_user() afin de lire les
    valeurs figées du snapshot plutôt que la copie de travail en base.
    """
    if not user.is_authenticated or not user.is_active:
        return Observation.objects.none()

    if not visit_queryset_for_user(user, visit.property).filter(pk=visit.pk).exists():
        return Observation.objects.none()

    base_qs = (
        Observation.objects.select_related(
            "property", "visit", "inspection_point", "component", "equipment", "space", "author"
        )
        .filter(visit=visit)
        .order_by(
            F("inspection_point__sort_order").asc(nulls_last=True),
            "observed_at",
            "created_at",
            "id",
        )
    )

    if can_view_internal_notes(user, visit.property):
        return base_qs

    snapshot = latest_published_snapshot(visit)
    if snapshot is not None:
        published_ids = [item["id"] for item in snapshot.observations_payload]
        return base_qs.filter(id__in=published_ids)

    if visit.status == VisitStatus.TO_REVIEW:
        return Observation.objects.none()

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


def _completeness_fields(comp: dict[str, Any]) -> dict[str, Any]:
    """Extrait les indicateurs de complétude normalisés pour les projections de visite."""
    return {
        "expected_points_count": comp["expected_points_count"],
        "inspected_points_count": comp["inspected_points_count"],
        "uninspected_points_count": comp["uninspected_points_count"],
        "unrecorded_points_count": comp["unrecorded_points_count"],
        "incomplete_points_count": comp["incomplete_points_count"],
        "is_complete": comp["is_complete"],
        "has_uninspected_points": comp["has_uninspected_points"],
        "explicitly_not_inspected_codes": list(comp["explicitly_not_inspected_codes"]),
        "unrecorded_point_codes": list(comp["unrecorded_point_codes"]),
    }


def serialize_visit_for_user(user: User, visit: Visit) -> dict[str, Any]:
    """
    Projection explicite par liste blanche (allow-list) selon le rôle.
    - Propriétaire / Occupant : lit strictement le dernier VisitPublishedSnapshot s'il existe
      (zéro fuite des brouillons en cours de correction, zéro internal_notes).
    - Intendant / Admin : lit la copie de travail courante avec internal_notes et indicateur correction.
    """
    authorized_visit = get_authorized_visit_or_403(user, visit.id)
    is_steward = can_view_internal_notes(user, authorized_visit.property)
    snapshot = latest_published_snapshot(authorized_visit)

    if not is_steward:
        if snapshot is not None:
            vp = snapshot.visit_payload
            published_status = (
                VisitStatus.ARCHIVED
                if authorized_visit.status == VisitStatus.ARCHIVED
                else VisitStatus.VALIDATED_SHARED
            )
            return {
                "id": vp["id"],
                "visit_code": vp["visit_code"],
                "property_id": vp["property_id"],
                "template_id": vp["template_id"],
                "visit_type": vp["visit_type"],
                "status": published_status,
                "scheduled_at": _parse_iso_dt(vp.get("scheduled_at")),
                "visited_at": _parse_iso_dt(vp.get("visited_at")),
                "weather_conditions": vp["weather_conditions"],
                "positive_highlights": vp["positive_highlights"],
                "owner_summary": vp["owner_summary"],
                "next_visit_recommendation": vp["next_visit_recommendation"],
                "published_to_owner_at": _parse_iso_dt(vp.get("published_to_owner_at")),
                "published_version": snapshot.version_number,
                "snapshot_published_at": snapshot.published_at,
                **_completeness_fields(vp["completeness"]),
            }

        if authorized_visit.status == VisitStatus.TO_REVIEW:
            raise PermissionDenied("Cette visite n'a pas encore de version publiée.")

        comp = authorized_visit.completeness_snapshot or compute_visit_completeness(authorized_visit)
        return {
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
            "published_version": 0,
            **_completeness_fields(comp),
        }

    # Projection Intendant / Admin (copie de travail courante + notes internes)
    if (
        authorized_visit.status in {VisitStatus.VALIDATED_SHARED, VisitStatus.ARCHIVED}
        and authorized_visit.completeness_snapshot
    ):
        comp = authorized_visit.completeness_snapshot
    else:
        comp = compute_visit_completeness(authorized_visit)

    return {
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
        "published_version": snapshot.version_number if snapshot else 0,
        "is_under_correction": (
            authorized_visit.status == VisitStatus.TO_REVIEW and snapshot is not None
        ),
        **_completeness_fields(comp),
        "internal_notes": authorized_visit.internal_notes,
    }


def serialize_observation_for_user(user: User, obs: Observation) -> dict[str, Any]:
    """
    Projection explicite par liste blanche (allow-list) d'une observation selon le rôle.
    - Propriétaire / Occupant sur une visite ayant un snapshot : retourne l'entrée figée du snapshot
      (même pendant une correction TO_REVIEW), sans jamais exposer internal_note ni les brouillons.
    - Intendant / Admin : retourne la copie de travail courante incluant internal_note.
    """
    authorized_obs = get_authorized_observation_or_403(user, obs.id)
    is_steward = can_view_internal_notes(user, authorized_obs.property)

    if authorized_obs.visit_id is not None and not is_steward:
        snapshot = latest_published_snapshot(authorized_obs.visit)
        if snapshot is not None:
            target_id = str(authorized_obs.id)
            for item in snapshot.observations_payload:
                if item["id"] == target_id:
                    return _deserialize_snapshot_observation(item)
            raise PermissionDenied("Cette observation n'appartient pas à la version publiée.")

    payload: dict[str, Any] = {
        "id": str(authorized_obs.id),
        "property_id": str(authorized_obs.property_id),
        "visit_id": str(authorized_obs.visit_id) if authorized_obs.visit_id else None,
        "inspection_point_id": (
            str(authorized_obs.inspection_point_id) if authorized_obs.inspection_point_id else None
        ),
        "inspection_point_code": (
            authorized_obs.inspection_point.code if authorized_obs.inspection_point_id else None
        ),
        "component_id": str(authorized_obs.component_id) if authorized_obs.component_id else None,
        "equipment_id": str(authorized_obs.equipment_id) if authorized_obs.equipment_id else None,
        "space_id": str(authorized_obs.space_id) if authorized_obs.space_id else None,
        "severity": authorized_obs.severity,
        "title": authorized_obs.title,
        "note": authorized_obs.note,
        "recommendation": authorized_obs.recommendation,
        "visibility": authorized_obs.visibility,
        "observed_at": authorized_obs.observed_at,
    }
    if is_steward:
        payload["internal_note"] = authorized_obs.internal_note
    return payload


def serialize_visit_observations_for_user(user: User, visit: Visit) -> list[dict[str, Any]]:
    """
    Retourne la liste ordonnée des observations projetées pour une visite selon le rôle :
    - Propriétaire / Occupant : lit strictement snapshot.observations_payload (fidèle, autonome,
      ordre et UUID préservés, zéro brouillon de correction).
    - Intendant / Admin : lit les observations courantes de travail.
    """
    authorized_visit = get_authorized_visit_or_403(user, visit.id)
    is_steward = can_view_internal_notes(user, authorized_visit.property)

    if not is_steward:
        snapshot = latest_published_snapshot(authorized_visit)
        if snapshot is not None:
            return [_deserialize_snapshot_observation(item) for item in snapshot.observations_payload]
        if authorized_visit.status == VisitStatus.TO_REVIEW:
            raise PermissionDenied("Cette visite n'a pas encore de version publiée.")

    return [
        serialize_observation_for_user(user, obs)
        for obs in observation_queryset_for_user(user, authorized_visit)
    ]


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
