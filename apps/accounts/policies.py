"""Couche centralisée de permissions serveur (anti-IDOR & cloisonnement par rôle)."""

from datetime import date
from uuid import UUID

from django.core.exceptions import PermissionDenied
from django.db.models import Q, QuerySet
from django.shortcuts import get_object_or_404
from django.utils import timezone

from apps.accounts.models import PropertyMembership, User
from apps.core.models import GlobalRole, RoleCode
from apps.properties.models import Property

# Capacités atomiques reconnues dans Role.permission_codes
PERM_VIEW_PROPERTY = "view_property"
PERM_EDIT_PROPERTY = "edit_property"
PERM_VIEW_INTERNAL_NOTES = "view_internal_notes"
PERM_VIEW_ACCESS_INSTRUCTIONS = "view_access_instructions"
PERM_CONDUCT_VISIT = "conduct_visit"
PERM_VALIDATE_VISIT = "validate_visit"
PERM_ASSIGN_CONTRACTOR = "assign_contractor"
PERM_UPLOAD_WORK_REPORT = "upload_work_report"
PERM_VIEW_DOCUMENTS = "view_documents"
PERM_MANAGE_PARTICIPANTS = "manage_participants"
PERM_VIEW_PARTICIPANTS = "view_participants"

INTERNAL_STEWARD_ROLE_CODES = {
    RoleCode.ARTEFACT_ADMIN,
    RoleCode.STEWARD_LEAD,
    RoleCode.STEWARD_SUPPORT,
}


def is_artefact_admin(user: User) -> bool:
    """Vrai si l'utilisateur actif est administrateur global Artefact."""
    return bool(
        user.is_authenticated
        and user.is_active
        and (user.is_superuser or user.global_role == GlobalRole.ARTEFACT_ADMIN)
    )


def active_memberships_queryset(user: User, today: date | None = None) -> QuerySet[PropertyMembership]:
    """Retourne les habilitations actives et dans leur fenêtre de validité."""
    if not user.is_authenticated or not user.is_active:
        return PropertyMembership.objects.none()
    ref_date = today or timezone.localdate()
    return (
        PropertyMembership.objects.select_related("role", "property")
        .filter(user=user, is_active=True)
        .filter(Q(valid_from__isnull=True) | Q(valid_from__lte=ref_date))
        .filter(Q(valid_until__isnull=True) | Q(valid_until__gte=ref_date))
    )


def get_membership(
    user: User, prop: Property, today: date | None = None
) -> PropertyMembership | None:
    """Retourne l'habilitation valide d'un utilisateur sur une propriété donnée."""
    if not user.is_authenticated or not user.is_active:
        return None
    return active_memberships_queryset(user, today=today).filter(property=prop).first()


def has_property_permission(user: User, prop: Property, permission_code: str) -> bool:
    """Vérifie côté serveur qu'un utilisateur détient une capacité atomique sur la propriété."""
    if not user.is_authenticated or not user.is_active:
        return False
    if is_artefact_admin(user):
        return True
    membership = get_membership(user, prop)
    if membership is None:
        return False
    return membership.role.has_permission(permission_code)


def can_view_property(user: User, prop: Property) -> bool:
    """Un fournisseur n'accède jamais à l'écran complet Propriété."""
    if not user.is_authenticated or not user.is_active:
        return False
    if is_artefact_admin(user):
        return True
    membership = get_membership(user, prop)
    if membership is None or membership.role.code == RoleCode.CONTRACTOR:
        return False
    return membership.role.has_permission(PERM_VIEW_PROPERTY)


def can_view_internal_notes(user: User, prop: Property) -> bool:
    """Strictement réservé aux intendants et administrateurs Artefact."""
    if not user.is_authenticated or not user.is_active:
        return False
    if is_artefact_admin(user):
        return True
    membership = get_membership(user, prop)
    if membership is None:
        return False
    if membership.role.code not in INTERNAL_STEWARD_ROLE_CODES:
        return False
    return membership.role.has_permission(PERM_VIEW_INTERNAL_NOTES)


def can_view_access_instructions(user: User, prop: Property) -> bool:
    """Les consignes d'accès globales ne sont jamais exposées aux fournisseurs."""
    if not user.is_authenticated or not user.is_active:
        return False
    if is_artefact_admin(user):
        return True
    membership = get_membership(user, prop)
    if membership is None or membership.role.code == RoleCode.CONTRACTOR:
        return False
    return membership.role.has_permission(PERM_VIEW_ACCESS_INSTRUCTIONS)


def can_view_participants_directory(user: User, prop: Property) -> bool:
    """L'annuaire Participants est bloqué (403) pour tout fournisseur."""
    if not user.is_authenticated or not user.is_active:
        return False
    if is_artefact_admin(user):
        return True
    membership = get_membership(user, prop)
    if membership is None or membership.role.code == RoleCode.CONTRACTOR:
        return False
    return membership.role.has_permission(PERM_VIEW_PARTICIPANTS)


def property_queryset_for_user(user: User) -> QuerySet[Property]:
    """QuerySet filtré des propriétés consultables par l'utilisateur connecté."""
    if not user.is_authenticated or not user.is_active:
        return Property.objects.none()
    if is_artefact_admin(user):
        return Property.objects.all()
    valid_property_ids = (
        active_memberships_queryset(user)
        .exclude(role__code=RoleCode.CONTRACTOR)
        .filter(role__permission_codes__contains=[PERM_VIEW_PROPERTY])
        .values_list("property_id", flat=True)
    )
    return Property.objects.filter(id__in=valid_property_ids)


def get_authorized_property_or_403(
    user: User,
    property_id: UUID | str,
    required_permission: str | None = PERM_VIEW_PROPERTY,
    allow_contractor: bool = False,
) -> Property:
    """
    Résout une propriété par son UUID et vérifie l'autorisation côté serveur.
    Protège directement contre les accès directs par URL / IDOR.
    """
    if not user.is_authenticated or not user.is_active:
        raise PermissionDenied("Authentification requise.")
    prop = get_object_or_404(Property, pk=property_id)
    if is_artefact_admin(user):
        return prop
    membership = get_membership(user, prop)
    if membership is None:
        raise PermissionDenied("Vous n'êtes pas habilité sur cette propriété.")
    if not allow_contractor and membership.role.code == RoleCode.CONTRACTOR:
        raise PermissionDenied("Accès refusé pour le profil fournisseur.")
    if required_permission and not membership.role.has_permission(required_permission):
        raise PermissionDenied("Permission insuffisante sur cette propriété.")
    return prop
