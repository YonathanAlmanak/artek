"""Vues socles Property (Phase 1 : consultation cloisonnée et anti-IDOR)."""

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render

from apps.accounts.policies import (
    can_view_access_instructions,
    can_view_internal_notes,
    get_authorized_property_or_403,
    property_queryset_for_user,
)
from apps.core.models import GlobalRole


@login_required
def property_list_view(request: HttpRequest) -> HttpResponse:
    """Liste uniquement les propriétés autorisées (interdit aux fournisseurs)."""
    if request.user.global_role == GlobalRole.CONTRACTOR and not request.user.is_superuser:
        raise PermissionDenied("Le répertoire des propriétés n'est pas accessible aux fournisseurs.")
    properties = property_queryset_for_user(request.user)
    return render(
        request,
        "properties/list.html",
        {"properties": properties},
    )


@login_required
def property_detail_view(request: HttpRequest, property_id) -> HttpResponse:
    """
    Affiche le dossier socle d'une propriété après vérification serveur stricte.
    Les notes internes et identifiants CRM/Nextcloud ne sont jamais transmis aux non-intendants.
    """
    prop = get_authorized_property_or_403(
        request.user,
        property_id,
        allow_contractor=False,
    )
    show_internal_notes = can_view_internal_notes(request.user, prop)
    show_access_instructions = can_view_access_instructions(request.user, prop)

    context = {
        "property": prop,
        "show_internal_notes": show_internal_notes,
        "show_access_instructions": show_access_instructions,
        "internal_notes_value": prop.internal_notes if show_internal_notes else None,
        "access_instructions_value": prop.access_instructions if show_access_instructions else None,
    }
    return render(request, "properties/detail.html", context)


@login_required
def property_internal_notes_partial(request: HttpRequest, property_id) -> HttpResponse:
    """
    Endpoint HTMX strictement réservé aux intendants Artefact.
    Un propriétaire ou fournisseur qui appelle cette URL reçoit HTTP 403.
    """
    prop = get_authorized_property_or_403(
        request.user,
        property_id,
        allow_contractor=False,
    )
    if not can_view_internal_notes(request.user, prop):
        raise PermissionDenied("Les notes internes Artefact sont confidentielles.")
    return render(
        request,
        "properties/partials/internal_notes.html",
        {"property": prop},
    )
