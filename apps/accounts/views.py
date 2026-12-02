"""Vues d'authentification et accueil opérationnel adapté aux rôles."""

from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView, LogoutView
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render

from apps.accounts.forms import ArtecAuthenticationForm
from apps.accounts.policies import (
    PERM_CONDUCT_VISIT,
    active_memberships_queryset,
    can_view_internal_notes,
    can_view_participants_directory,
    get_authorized_property_or_403,
    has_property_permission,
    property_queryset_for_user,
)
from apps.core.models import GlobalRole
from apps.inspections.models import Observation, ObservationSeverity, VisitStatus, VisitType
from apps.inspections.presenters import list_authorized_visit_summaries
from apps.properties.models import PropertyStatus
from apps.timeline.policies import activity_queryset_for_user


class ArtecLoginView(LoginView):
    template_name = "accounts/login.html"
    authentication_form = ArtecAuthenticationForm
    redirect_authenticated_user = True


class ArtecLogoutView(LogoutView):
    pass


@login_required
def home_view(request: HttpRequest) -> HttpResponse:
    """
    Écran d'accueil opérationnel adapté au profil connecté :
    - Intendant : actions immédiates ('À traiter maintenant'), cartes propriétés avec raccourci
      BSI / reprise de visite, et activité récente.
    - Propriétaire : propriétés accessibles, derniers rapports publiés et activité OWNER_VISIBLE.
    - Fournisseur : espace partenaire cloisonné (Phase 4).
    """
    user = request.user
    visible_properties = list(property_queryset_for_user(user))
    memberships = active_memberships_queryset(user)
    is_contractor = user.global_role == GlobalRole.CONTRACTOR and not user.is_superuser
    is_steward = user.global_role in {GlobalRole.STEWARD, GlobalRole.ARTEFACT_ADMIN} or user.is_superuser
    is_owner = user.global_role == GlobalRole.OWNER and not user.is_superuser

    property_cards: list[dict] = []
    action_items: list[dict] = []
    recent_activities: list = []

    if not is_contractor:
        for prop in visible_properties:
            can_conduct = has_property_permission(user, prop, PERM_CONDUCT_VISIT)
            is_steward_on_prop = can_view_internal_notes(user, prop)
            serialized_visits = list_authorized_visit_summaries(user, prop)

            active_visit = next(
                (v for v in serialized_visits if v["status"] == VisitStatus.IN_PROGRESS), None
            )
            planned_visit = next(
                (v for v in serialized_visits if v["status"] == VisitStatus.PLANNED), None
            )
            latest_visit = serialized_visits[0] if serialized_visits else None
            has_any_bsi = any(v["visit_type"] == VisitType.BSI for v in serialized_visits)
            needs_bsi = prop.status == PropertyStatus.ONBOARDING and not has_any_bsi

            property_cards.append(
                {
                    "property": prop,
                    "can_conduct_visit": can_conduct,
                    "active_visit": active_visit,
                    "planned_visit": planned_visit,
                    "latest_visit": latest_visit,
                    "needs_bsi": needs_bsi,
                }
            )

            if is_steward_on_prop:
                for v in serialized_visits:
                    if v["status"] == VisitStatus.IN_PROGRESS:
                        action_items.append(
                            {
                                "kind": "IN_PROGRESS",
                                "badge": "En cours",
                                "title": f"{prop.name} — {v['visit_type_display']} ({v['visit_code']})",
                                "subtitle": (
                                    f"{v['recorded_points_count']}/{v['expected_points_count']} points documentés"
                                ),
                                "cta_label": "Reprendre",
                                "visit_id": v["id"],
                                "property_id": None,
                            }
                        )
                    elif v["status"] == VisitStatus.TO_REVIEW:
                        action_items.append(
                            {
                                "kind": "TO_REVIEW",
                                "badge": "À relire",
                                "title": f"{prop.name} — {v['visit_type_display']} ({v['visit_code']})",
                                "subtitle": "Visite soumise à révision avant publication",
                                "cta_label": "Relire",
                                "visit_id": v["id"],
                                "property_id": None,
                            }
                        )
                    elif v["status"] == VisitStatus.PLANNED:
                        action_items.append(
                            {
                                "kind": "PLANNED",
                                "badge": "Planifiée",
                                "title": f"{prop.name} — {v['visit_type_display']} ({v['visit_code']})",
                                "subtitle": "Prête à démarrer sur le terrain",
                                "cta_label": "Ouvrir",
                                "visit_id": v["id"],
                                "property_id": None,
                            }
                        )

                if can_conduct and needs_bsi:
                    action_items.append(
                        {
                            "kind": "BSI_NEEDED",
                            "badge": "BSI à réaliser",
                            "title": f"{prop.name} ({prop.reference_code})",
                            "subtitle": "Dossier en prise en charge — aucune visite BSI démarrée",
                            "cta_label": "Lancer le BSI",
                            "visit_id": None,
                            "property_id": prop.id,
                        }
                    )

                safety_obs = (
                    Observation.objects.select_related("visit", "inspection_point")
                    .filter(
                        property=prop,
                        severity=ObservationSeverity.SAFETY,
                        visit__isnull=False,
                    )
                    .exclude(visit__status=VisitStatus.ARCHIVED)
                    .order_by("-observed_at")[:3]
                )
                for obs in safety_obs:
                    action_items.append(
                        {
                            "kind": "SAFETY",
                            "badge": "Sécurité",
                            "title": f"{prop.name} — {obs.title}",
                            "subtitle": f"Visite {obs.visit.visit_code}",
                            "cta_label": "Consulter",
                            "visit_id": str(obs.visit_id),
                            "property_id": None,
                        }
                    )

            recent_activities.extend(list(activity_queryset_for_user(user, prop)[:5]))

        recent_activities.sort(key=lambda a: a.occurred_at, reverse=True)
        recent_activities = recent_activities[:5]

    context = {
        "visible_properties": visible_properties,
        "property_cards": property_cards,
        "action_items": action_items,
        "recent_activities": recent_activities,
        "memberships": memberships,
        "is_contractor": is_contractor,
        "is_steward": is_steward,
        "is_owner": is_owner,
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
