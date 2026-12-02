"""Politiques d'accès serveur pour le fil chronologique ActivityLog."""

from django.db.models import QuerySet

from apps.accounts.models import User
from apps.accounts.policies import (
    can_view_internal_notes,
    get_membership,
    is_artefact_admin,
)
from apps.core.models import RoleCode, VisibilityLevel
from apps.properties.models import Property
from apps.timeline.models import ActivityLog


def activity_queryset_for_user(user: User, prop: Property) -> QuerySet[ActivityLog]:
    """
    Retourne les événements chronologiques d'une propriété filtrés côté serveur
    selon l'habilitation active et la visibilité autorisée du profil lecteur.
    """
    if not user.is_authenticated or not user.is_active:
        return ActivityLog.objects.none()

    base_qs = ActivityLog.objects.select_related("actor").filter(property=prop)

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
