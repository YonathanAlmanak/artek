"""Vues d'authentification et accueil socle adapté aux rôles."""

from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView, LogoutView
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render

from apps.accounts.forms import ArtecAuthenticationForm
from apps.accounts.policies import (
    active_memberships_queryset,
    can_view_participants_directory,
    get_authorized_property_or_403,
    property_queryset_for_user,
)
from apps.core.models import GlobalRole


class ArtecLoginView(LoginView):
    template_name = "accounts/login.html"
    authentication_form = ArtecAuthenticationForm
    redirect_authenticated_user = True


class ArtecLogoutView(LogoutView):
    pass


@login_required
def home_view(request: HttpRequest) -> HttpResponse:
    """
    Écran d'accueil Phase 1 adapté au profil connecté.
    Prépare la navigation vers le dossier pilote sans exposer de données interdites.
    """
    user = request.user
    visible_properties = property_queryset_for_user(user)
    memberships = active_memberships_queryset(user)

    context = {
        "visible_properties": visible_properties,
        "memberships": memberships,
        "is_contractor": user.global_role == GlobalRole.CONTRACTOR,
        "is_steward": user.global_role in {GlobalRole.STEWARD, GlobalRole.ARTEFACT_ADMIN},
        "is_owner": user.global_role == GlobalRole.OWNER,
    }
    return render(request, "accounts/home.html", context)


@login_required
def participants_directory_stub(request: HttpRequest, property_id) -> HttpResponse:
    """
    Point d'entrée socle Participants (Phase 1 : vérification RBAC serveur anti-IDOR).
    Bloque explicitement tout fournisseur (HTTP 403).
    """
    prop = get_authorized_property_or_403(
        request.user,
        property_id,
        allow_contractor=False,
    )
    if not can_view_participants_directory(request.user, prop):
        from django.core.exceptions import PermissionDenied

        raise PermissionDenied("Accès refusé à l'annuaire des participants.")

    return render(
        request,
        "accounts/participants_stub.html",
        {
            "property": prop,
            "memberships": prop.memberships.select_related("user", "role").filter(is_active=True),
        },
    )
