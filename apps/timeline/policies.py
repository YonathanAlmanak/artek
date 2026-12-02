"""Politiques d'accès serveur, contrôle direct anti-IDOR et projections allow-list pour ActivityLog."""

from typing import Any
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
from apps.properties.models import Property
from apps.timeline.models import ActivityLog

FORBIDDEN_PAYLOAD_KEYS = frozenset(
    {
        "internal_notes",
        "internal_note",
        "access_instructions",
        "email",
        "phone",
        "password",
        "original_storage_key",
        "storage_backend",
        "thumbnail_storage_key",
        "optimized_storage_key",
        "raw_text",
    }
)


def activity_queryset_for_user(user: User, prop: Property) -> QuerySet[ActivityLog]:
    """
    Retourne les événements chronologiques d'une propriété filtrés côté serveur
    selon l'habilitation active et la visibilité autorisée du profil lecteur.
    """
    if not user.is_authenticated or not user.is_active:
        return ActivityLog.objects.none()

    base_qs = ActivityLog.objects.select_related("actor", "property").filter(property=prop)

    if is_artefact_admin(user):
        return base_qs

    membership = get_membership(user, prop)
    if membership is None:
        return ActivityLog.objects.none()

    if can_view_internal_notes(user, prop):
        return base_qs

    if membership.role.code == RoleCode.CONTRACTOR:
        return base_qs.filter(visibility=VisibilityLevel.CONTRACTOR_SHARED)

    # Propriétaire ou occupant : jamais INTERNAL_ONLY
    return base_qs.filter(
        visibility__in=[VisibilityLevel.OWNER_VISIBLE, VisibilityLevel.CONTRACTOR_SHARED]
    )


def get_authorized_activity_or_403(user: User, activity_id: UUID | str) -> ActivityLog:
    """
    Résout un ActivityLog par UUID et contrôle explicitement l'autorisation côté serveur
    selon le rôle et la propriété (protection anti-IDOR individuelle).
    """
    if not user.is_authenticated or not user.is_active:
        raise PermissionDenied("Authentification requise.")

    entry = get_object_or_404(
        ActivityLog.objects.select_related("property", "actor"),
        pk=activity_id,
    )
    if not activity_queryset_for_user(user, entry.property).filter(pk=entry.pk).exists():
        raise PermissionDenied("Accès refusé à cet événement patrimonial.")
    return entry


def serialize_activity_for_user(user: User, entry: ActivityLog) -> dict[str, Any]:
    """
    Projection explicite allow-list d'un événement ActivityLog selon le rôle :
    - Vérifie l'accès individuel via get_authorized_activity_or_403 (anti-IDOR).
    - N'expose jamais de clés confidentielles dans payload.
    - Pour un fournisseur (CONTRACTOR), la clé payload est omise (cf. dictionnaire de données).
    """
    authorized = get_authorized_activity_or_403(user, entry.id)
    is_steward = is_artefact_admin(user) or can_view_internal_notes(user, authorized.property)
    membership = None if is_steward else get_membership(user, authorized.property)
    is_contractor = membership is not None and membership.role.code == RoleCode.CONTRACTOR

    data: dict[str, Any] = {
        "id": str(authorized.id),
        "property_id": str(authorized.property_id),
        "actor_id": str(authorized.actor_id) if authorized.actor_id else None,
        "event_type": authorized.event_type,
        "target_model": authorized.target_model,
        "target_object_id": str(authorized.target_object_id),
        "summary": authorized.summary,
        "visibility": authorized.visibility,
        "occurred_at": authorized.occurred_at,
    }
    if not is_contractor:
        raw_payload = authorized.payload if isinstance(authorized.payload, dict) else {}
        data["payload"] = {
            k: v for k, v in raw_payload.items() if k not in FORBIDDEN_PAYLOAD_KEYS
        }
    return data
