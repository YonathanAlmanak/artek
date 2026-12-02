"""Vues web mobile-first du parcours Visite & BSI — Cycle 3.3C (Tranche 1)."""

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.accounts.policies import (
    PERM_CONDUCT_VISIT,
    PERM_VALIDATE_VISIT,
    can_view_internal_notes,
    get_authorized_property_or_403,
    has_property_permission,
    property_queryset_for_user,
)
from apps.core.models import GlobalRole
from apps.inspections.forms import VisitCreateForm
from apps.inspections.models import (
    InspectionPointSection,
    VisitStatus,
    VisitType,
)
from apps.inspections.policies import (
    get_authorized_visit_or_403,
    serialize_visit_for_user,
    serialize_visit_observations_for_user,
)
from apps.inspections.presenters import (
    SEVERITY_LABELS,
    VISIT_TYPE_LABELS,
    enrich_visit_for_ui,
    list_authorized_visit_summaries,
)
from apps.inspections.services import (
    active_points_for_property,
    create_and_optionally_start_visit,
    generate_next_visit_code,
    get_default_inspection_template,
    start_visit,
)
from apps.properties.models import PropertyStatus


@login_required
@require_GET
def visit_list_view(request: HttpRequest) -> HttpResponse:
    """Vue transversale des visites autorisées (bloquée 403 pour les fournisseurs)."""
    user = request.user
    if user.global_role == GlobalRole.CONTRACTOR and not user.is_superuser:
        raise PermissionDenied("L'espace visites n'est pas accessible aux fournisseurs.")

    properties = list(property_queryset_for_user(user))
    is_steward_user = user.global_role in {GlobalRole.STEWARD, GlobalRole.ARTEFACT_ADMIN} or user.is_superuser

    in_progress_visits: list[dict] = []
    to_review_visits: list[dict] = []
    planned_visits: list[dict] = []
    published_visits: list[dict] = []
    launchable_properties: list[dict] = []

    for prop in properties:
        can_conduct = has_property_permission(user, prop, PERM_CONDUCT_VISIT)
        if can_conduct:
            launchable_properties.append(
                {
                    "property": prop,
                    "is_onboarding": prop.status == PropertyStatus.ONBOARDING,
                }
            )
        for entry in list_authorized_visit_summaries(user, prop):
            entry["can_conduct_visit"] = can_conduct
            status = entry["status"]
            if status == VisitStatus.IN_PROGRESS:
                in_progress_visits.append(entry)
            elif status == VisitStatus.TO_REVIEW:
                to_review_visits.append(entry)
            elif status == VisitStatus.PLANNED:
                planned_visits.append(entry)
            else:
                published_visits.append(entry)

    return render(
        request,
        "inspections/visit_list.html",
        {
            "is_steward_user": is_steward_user,
            "in_progress_visits": in_progress_visits,
            "to_review_visits": to_review_visits,
            "planned_visits": planned_visits,
            "published_visits": published_visits,
            "launchable_properties": launchable_properties,
            "total_visits_count": (
                len(in_progress_visits)
                + len(to_review_visits)
                + len(planned_visits)
                + len(published_visits)
            ),
        },
    )


@login_required
@require_http_methods(["GET", "POST"])
def visit_create_view(request: HttpRequest, property_id) -> HttpResponse:
    """Création et démarrage optionnel d'une visite (BSI présélectionné en ONBOARDING)."""
    prop = get_authorized_property_or_403(
        request.user,
        property_id,
        required_permission=PERM_CONDUCT_VISIT,
        allow_contractor=False,
    )
    template = get_default_inspection_template()
    suggested_code = generate_next_visit_code(prop)

    requested_type = request.GET.get("type", "").strip().upper()
    default_type = (
        requested_type
        if requested_type in VISIT_TYPE_LABELS
        else (VisitType.BSI if prop.status == PropertyStatus.ONBOARDING else VisitType.REGULAR_MAINTENANCE)
    )

    applicable_points = (
        list(active_points_for_property(template=template, prop=prop)) if template is not None else []
    )
    core_points_count = sum(1 for p in applicable_points if p.section == InspectionPointSection.CORE)
    module_points_count = sum(
        1 for p in applicable_points if p.section == InspectionPointSection.MODULE
    )

    if request.method == "POST":
        form = VisitCreateForm(request.POST)
        if template is None:
            form.add_error(None, "Aucun modèle de grille d'inspection actif n'est configuré.")
            status_code = 422
        elif form.is_valid():
            try:
                visit = create_and_optionally_start_visit(
                    actor=request.user,
                    prop=prop,
                    template=template,
                    visit_type=form.cleaned_data["visit_type"],
                    visit_code=form.cleaned_data["visit_code"],
                    weather_conditions=form.cleaned_data["weather_conditions"],
                    start_immediately=form.cleaned_data["start_immediately"],
                )
            except ValidationError as exc:
                form.add_error(None, exc)
                status_code = 422
            else:
                return redirect("inspections:visit-detail", visit_id=visit.id)
        else:
            status_code = 422
    else:
        form = VisitCreateForm(
            initial={
                "visit_type": default_type,
                "visit_code": suggested_code,
                "start_immediately": True,
            }
        )
        status_code = 200

    return render(
        request,
        "inspections/visit_create.html",
        {
            "property": prop,
            "template": template,
            "form": form,
            "suggested_code": suggested_code,
            "core_points_count": core_points_count,
            "module_points_count": module_points_count,
            "total_points_count": len(applicable_points),
        },
        status=status_code,
    )


@login_required
@require_POST
def visit_start_view(request: HttpRequest, visit_id) -> HttpResponse:
    """Transition contrôlée PLANNED -> IN_PROGRESS via le service métier start_visit()."""
    visit = get_authorized_visit_or_403(request.user, visit_id)
    if not has_property_permission(request.user, visit.property, PERM_CONDUCT_VISIT):
        raise PermissionDenied("Vous n'avez pas la permission de démarrer cette visite.")
    try:
        start_visit(actor=request.user, visit=visit)
    except ValidationError:
        pass
    return redirect("inspections:visit-detail", visit_id=visit.id)


@login_required
@require_GET
def visit_detail_view(request: HttpRequest, visit_id) -> HttpResponse:
    """
    Écran de visite terrain / reprise (Intendant) ou rapport publié (Propriétaire).
    Utilise exclusivement serialize_visit_for_user() et serialize_visit_observations_for_user().
    """
    visit = get_authorized_visit_or_403(request.user, visit_id)
    prop = visit.property
    is_steward_view = can_view_internal_notes(request.user, prop)
    can_conduct = has_property_permission(request.user, prop, PERM_CONDUCT_VISIT)
    can_validate = has_property_permission(request.user, prop, PERM_VALIDATE_VISIT)

    serialized_visit = enrich_visit_for_ui(serialize_visit_for_user(request.user, visit), prop)
    observations = serialize_visit_observations_for_user(request.user, visit)
    for obs in observations:
        obs["severity_display"] = SEVERITY_LABELS.get(obs["severity"], obs["severity"])

    obs_by_point_id = {
        obs["inspection_point_id"]: obs
        for obs in observations
        if obs.get("inspection_point_id") is not None
    }

    core_point_rows: list[dict] = []
    module_point_rows: list[dict] = []
    if is_steward_view:
        for point in active_points_for_property(template=visit.template, prop=prop):
            row = {
                "point": point,
                "observation": obs_by_point_id.get(str(point.id)),
            }
            if point.section == InspectionPointSection.CORE:
                core_point_rows.append(row)
            else:
                module_point_rows.append(row)

    expected_count = serialized_visit.get("expected_points_count", 0)
    unrecorded_count = serialized_visit.get("unrecorded_points_count", 0)
    recorded_count = max(expected_count - unrecorded_count, 0)
    completion_pct = int((recorded_count * 100) / expected_count) if expected_count > 0 else 0

    return render(
        request,
        "inspections/visit_detail.html",
        {
            "property": prop,
            "visit_obj": visit if is_steward_view else None,
            "visit": serialized_visit,
            "observations": observations,
            "is_steward_view": is_steward_view,
            "can_conduct_visit": can_conduct,
            "can_validate_visit": can_validate,
            "core_point_rows": core_point_rows,
            "module_point_rows": module_point_rows,
            "recorded_points_count": recorded_count,
            "completion_pct": completion_pct,
            "buildings": prop.buildings.filter(is_active=True) if is_steward_view else [],
        },
    )
