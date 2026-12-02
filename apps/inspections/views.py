"""Vues web mobile-first du parcours Visite & BSI — Cycle 3.3C (Tranches 1 & 2)."""

from typing import Any
from uuid import UUID

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.accounts.policies import (
    PERM_CONDUCT_VISIT,
    PERM_EDIT_PROPERTY,
    PERM_VALIDATE_VISIT,
    can_view_internal_notes,
    get_authorized_property_or_403,
    has_property_permission,
    property_queryset_for_user,
)
from apps.core.models import GlobalRole, VisibilityLevel
from apps.inspections.forms import (
    AdhocObservationForm,
    GridObservationForm,
    VisitCreateForm,
)
from apps.inspections.models import (
    InspectionPoint,
    InspectionPointSection,
    Observation,
    ObservationSeverity,
    SyncConflictError,
    Visit,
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
    create_observation,
    generate_next_visit_code,
    get_default_inspection_template,
    get_previous_visit_observations_by_point,
    save_grid_point_observation,
    start_visit,
    update_observation,
)
from apps.properties.catalog import PROPERTY_FEATURES_CATALOG
from apps.properties.forms import PropertyProfileFeaturesForm
from apps.properties.models import Property, PropertyStatus, Space
from apps.properties.services import update_property_profile_features

_LOCKED_VISIT_STATUSES = frozenset({VisitStatus.VALIDATED_SHARED, VisitStatus.ARCHIVED})

SEVERITY_PILL_OPTIONS: tuple[dict[str, str], ...] = (
    {"value": ObservationSeverity.RAS, "label": "RAS", "short": "RAS"},
    {"value": ObservationSeverity.INDICE, "label": "Indice", "short": "Indice"},
    {"value": ObservationSeverity.DEFECT, "label": "Défectuosité", "short": "Défect."},
    {"value": ObservationSeverity.SAFETY, "label": "Sécurité", "short": "Sécurité"},
    {"value": ObservationSeverity.NOT_INSPECTED, "label": "Non inspecté", "short": "Non insp."},
)


def _require_steward_visit_edit(request: HttpRequest, visit: Visit) -> None:
    """Vérifie PERM_CONDUCT_VISIT et can_view_internal_notes pour la saisie terrain intendant."""
    if not (
        has_property_permission(request.user, visit.property, PERM_CONDUCT_VISIT)
        and can_view_internal_notes(request.user, visit.property)
    ):
        raise PermissionDenied("Action réservée aux intendants habilités sur cette propriété.")


def _progress_context(user, visit: Visit) -> dict[str, Any]:
    """Calcule la projection de progression à jour de la visite."""
    serialized = enrich_visit_for_ui(serialize_visit_for_user(user, visit), visit.property)
    expected_count = serialized.get("expected_points_count", 0)
    recorded_count = serialized.get("recorded_points_count", 0)
    completion_pct = int((recorded_count * 100) / expected_count) if expected_count > 0 else 0
    return {
        "visit": serialized,
        "recorded_points_count": recorded_count,
        "expected_points_count": expected_count,
        "completion_pct": completion_pct,
    }


def _profile_panel_context(prop: Property) -> dict[str, Any]:
    active_set = set(prop.active_feature_codes or [])
    return {
        "mvp_features": [
            {"spec": f, "active": f.code in active_set}
            for f in PROPERTY_FEATURES_CATALOG
            if f.wave == "MVP_WAVE_1"
        ],
        "wave2_features": [
            {"spec": f, "active": f.code in active_set}
            for f in PROPERTY_FEATURES_CATALOG
            if f.wave == "WAVE_2_PLANNED"
        ],
        "active_feature_count": len(active_set),
    }


def _build_grid_point_rows(
    *,
    user,
    visit: Visit,
    previous_by_code: dict[str, dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Construit les lignes CORE, MODULE et les observations ponctuelles pour la vue terrain."""
    observations = serialize_visit_observations_for_user(user, visit)
    for obs in observations:
        obs["severity_display"] = SEVERITY_LABELS.get(obs["severity"], obs["severity"])

    obs_by_point_id = {
        obs["inspection_point_id"]: obs
        for obs in observations
        if obs.get("inspection_point_id") is not None
    }
    adhoc_observations = [obs for obs in observations if obs.get("inspection_point_id") is None]

    # Enrichit les cibles lisibles des observations ponctuelles
    if adhoc_observations:
        adhoc_ids = [obs["id"] for obs in adhoc_observations]
        targets_by_id = {
            str(o.id): {
                "space_name": o.space.name if o.space_id else "",
                "component_name": o.component.name if o.component_id else "",
                "equipment_name": o.equipment.name if o.equipment_id else "",
            }
            for o in Observation.objects.select_related("space", "component", "equipment").filter(
                pk__in=adhoc_ids
            )
        }
        for obs in adhoc_observations:
            obs.update(targets_by_id.get(obs["id"], {}))

    core_rows: list[dict[str, Any]] = []
    module_rows: list[dict[str, Any]] = []
    for point in active_points_for_property(template=visit.template, prop=visit.property):
        row = {
            "point": point,
            "observation": obs_by_point_id.get(str(point.id)),
            "previous": previous_by_code.get(point.code),
        }
        if point.section == InspectionPointSection.CORE:
            core_rows.append(row)
        else:
            module_rows.append(row)

    return core_rows, module_rows, adhoc_observations


def _resolve_visit_point_or_404(visit: Visit, point_code: str) -> InspectionPoint:
    """Résout un point de la grille de la visite par code (insensible à la casse)."""
    clean_code = (point_code or "").strip().upper()
    point = InspectionPoint.objects.filter(
        template=visit.template, code=clean_code, is_active=True
    ).first()
    if point is None:
        raise Http404("Point d'inspection introuvable dans la grille de cette visite.")
    return point


def _build_point_navigation(visit: Visit, current_point: InspectionPoint) -> dict[str, Any]:
    """Calcule les points précédent / suivant et la liste d'accès rapide dans la visite."""
    applicable = list(active_points_for_property(template=visit.template, prop=visit.property))
    codes = [p.code for p in applicable]
    if current_point.code not in codes:
        applicable.append(current_point)
        codes.append(current_point.code)
    idx = codes.index(current_point.code)
    return {
        "applicable_points": applicable,
        "prev_point": applicable[idx - 1] if idx > 0 else None,
        "next_point": applicable[idx + 1] if idx + 1 < len(applicable) else None,
        "point_index": idx + 1,
        "points_total": len(applicable),
    }


def _grid_form_for_point(
    prop: Property,
    existing_obs: Observation | None,
    *,
    default_space_id: str | None = None,
) -> GridObservationForm:
    if existing_obs is not None:
        initial = {
            "severity": existing_obs.severity,
            "space": existing_obs.space_id,
            "note": existing_obs.note,
            "recommendation": existing_obs.recommendation,
            "internal_note": existing_obs.internal_note,
            "visibility": existing_obs.visibility,
            "expected_revision": existing_obs.revision,
        }
    else:
        initial = {
            "severity": ObservationSeverity.RAS,
            "space": default_space_id or None,
            "visibility": VisibilityLevel.OWNER_VISIBLE,
        }
    return GridObservationForm(prop=prop, initial=initial)


@login_required
@require_GET
def visit_list_view(request: HttpRequest) -> HttpResponse:
    """Vue transversale des visites autorisées (bloquée 403 pour les fournisseurs)."""
    user = request.user
    if user.global_role == GlobalRole.CONTRACTOR and not user.is_superuser:
        raise PermissionDenied("L'espace visites n'est pas accessible aux fournisseurs.")

    properties = list(property_queryset_for_user(user))
    is_steward_user = (
        user.global_role in {GlobalRole.STEWARD, GlobalRole.ARTEFACT_ADMIN} or user.is_superuser
    )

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
        else (
            VisitType.BSI
            if prop.status == PropertyStatus.ONBOARDING
            else VisitType.REGULAR_MAINTENANCE
        )
    )

    applicable_points = (
        list(active_points_for_property(template=template, prop=prop))
        if template is not None
        else []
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
    can_edit_property = has_property_permission(request.user, prop, PERM_EDIT_PROPERTY)
    can_validate = has_property_permission(request.user, prop, PERM_VALIDATE_VISIT)
    is_locked = visit.status in _LOCKED_VISIT_STATUSES

    progress = _progress_context(request.user, visit)
    observations = serialize_visit_observations_for_user(request.user, visit)
    for obs in observations:
        obs["severity_display"] = SEVERITY_LABELS.get(obs["severity"], obs["severity"])

    core_point_rows: list[dict[str, Any]] = []
    module_point_rows: list[dict[str, Any]] = []
    adhoc_observations: list[dict[str, Any]] = []
    previous_by_code: dict[str, dict[str, Any]] = {}
    adhoc_form = None
    has_adhoc_targets = False
    profile_ctx: dict[str, Any] = {}
    buildings: list = []
    spaces: list = []

    if is_steward_view:
        previous_by_code = get_previous_visit_observations_by_point(
            visit=visit, include_internal_notes=True
        )
        core_point_rows, module_point_rows, adhoc_observations = _build_grid_point_rows(
            user=request.user, visit=visit, previous_by_code=previous_by_code
        )
        adhoc_form = AdhocObservationForm(prop=prop)
        has_adhoc_targets = (
            prop.spaces.exists()
            or prop.components.filter(is_active=True).exists()
            or prop.equipments.exclude(operational_status="REPLACED").exists()
        )
        profile_ctx = _profile_panel_context(prop)
        buildings = list(prop.buildings.filter(is_active=True).order_by("name"))
        spaces = list(prop.spaces.select_related("building").order_by("building__name", "name"))

    return render(
        request,
        "inspections/visit_detail.html",
        {
            "property": prop,
            "visit_obj": visit if is_steward_view else None,
            "observations": observations,
            "is_steward_view": is_steward_view,
            "is_locked": is_locked,
            "can_conduct_visit": can_conduct and not is_locked,
            "can_edit_profile": can_conduct and can_edit_property and not is_locked,
            "can_validate_visit": can_validate,
            "core_point_rows": core_point_rows,
            "module_point_rows": module_point_rows,
            "adhoc_observations": adhoc_observations,
            "adhoc_form": adhoc_form,
            "has_adhoc_targets": has_adhoc_targets,
            "severity_options": SEVERITY_PILL_OPTIONS,
            "buildings": buildings,
            "spaces": spaces,
            "selected_space_id": request.GET.get("space", ""),
            **progress,
            **profile_ctx,
        },
    )


@login_required
@require_GET
def visit_point_detail_view(request: HttpRequest, visit_id, point_code: str) -> HttpResponse:
    """Écran mobile-first 1-main de qualification et documentation d'un point BSI."""
    visit = get_authorized_visit_or_403(request.user, visit_id)
    _require_steward_visit_edit(request, visit)

    prop = visit.property
    point = _resolve_visit_point_or_404(visit, point_code)
    existing_obs = (
        Observation.objects.select_related("space", "space__building")
        .filter(
            visit=visit,
            inspection_point=point,
            component__isnull=True,
            equipment__isnull=True,
        )
        .first()
    )
    previous_map = get_previous_visit_observations_by_point(
        visit=visit, include_internal_notes=True
    )
    nav = _build_point_navigation(visit, point)
    progress = _progress_context(request.user, visit)
    is_locked = visit.status in _LOCKED_VISIT_STATUSES

    form = _grid_form_for_point(
        prop, existing_obs, default_space_id=request.GET.get("space")
    )

    return render(
        request,
        "inspections/point_detail.html",
        {
            "property": prop,
            "visit_obj": visit,
            "point": point,
            "observation": existing_obs,
            "observation_severity_display": (
                SEVERITY_LABELS.get(existing_obs.severity, existing_obs.severity)
                if existing_obs is not None
                else None
            ),
            "previous_observation": previous_map.get(point.code),
            "form": form,
            "is_locked": is_locked,
            "severity_options": SEVERITY_PILL_OPTIONS,
            "buildings": list(prop.buildings.filter(is_active=True).order_by("name")),
            **nav,
            **progress,
        },
    )


@login_required
@require_POST
def visit_point_save_view(request: HttpRequest, visit_id, point_code: str) -> HttpResponse:
    """
    Sauvegarde 1-tap rapide (quick_mode=1) ou formulaire complet d'un point BSI.
    Retourne le fragment mis à jour + barre de progression OOB (200),
    conflit de révision / visite verrouillée (409) ou erreur de validation (422).
    """
    visit = get_authorized_visit_or_403(request.user, visit_id)
    _require_steward_visit_edit(request, visit)

    prop = visit.property
    point = _resolve_visit_point_or_404(visit, point_code)
    quick_mode = request.POST.get("quick_mode") == "1"

    raw_rev = (request.POST.get("expected_revision") or "").strip()
    expected_revision: int | None = None
    if raw_rev:
        try:
            expected_revision = int(raw_rev)
        except ValueError:
            expected_revision = -1

    feedback_message = ""
    conflict_message = ""
    status_code = 200
    saved_obs: Observation | None = None

    if quick_mode:
        severity = (request.POST.get("severity") or "").strip()
        space_obj = None
        raw_space_id = (request.POST.get("space") or "").strip()
        if raw_space_id:
            try:
                parsed_space_uuid = UUID(raw_space_id)
            except ValueError:
                status_code = 422
            else:
                space_obj = Space.objects.filter(pk=parsed_space_uuid, property=prop).first()
                if space_obj is None:
                    status_code = 422
        if status_code == 200:
            if severity not in ObservationSeverity.values:
                status_code = 422
            else:
                try:
                    saved_obs, _ = save_grid_point_observation(
                        actor=request.user,
                        visit=visit,
                        inspection_point=point,
                        severity=severity,
                        expected_revision=expected_revision,
                        quick_mode=True,
                        space=space_obj,
                    )
                    feedback_message = f"Enregistré ({SEVERITY_LABELS[saved_obs.severity]}, rév. {saved_obs.revision})."
                except SyncConflictError as exc:
                    conflict_message = exc.messages[0] if exc.messages else str(exc)
                    status_code = 409
                except ValidationError as exc:
                    conflict_message = exc.messages[0] if exc.messages else str(exc)
                    status_code = 422

        visit.refresh_from_db()
        current_obs = (
            Observation.objects.select_related("space")
            .filter(
                visit=visit,
                inspection_point=point,
                component__isnull=True,
                equipment__isnull=True,
            )
            .first()
        )
        obs_dict = None
        if current_obs is not None:
            obs_dict = {
                "id": str(current_obs.id),
                "severity": current_obs.severity,
                "severity_display": SEVERITY_LABELS.get(current_obs.severity, current_obs.severity),
                "note": current_obs.note,
                "internal_note": current_obs.internal_note,
                "visibility": current_obs.visibility,
                "revision": current_obs.revision,
            }
        previous_map = get_previous_visit_observations_by_point(
            visit=visit, include_internal_notes=True
        )
        progress = _progress_context(request.user, visit)
        return render(
            request,
            "inspections/partials/point_card.html",
            {
                "property": prop,
                "visit_obj": visit,
                "row": {
                    "point": point,
                    "observation": obs_dict,
                    "previous": previous_map.get(point.code),
                },
                "is_locked": visit.status in _LOCKED_VISIT_STATUSES,
                "can_conduct_visit": visit.status not in _LOCKED_VISIT_STATUSES,
                "severity_options": SEVERITY_PILL_OPTIONS,
                "feedback_message": feedback_message,
                "conflict_message": conflict_message,
                "include_oob_progress": True,
                **progress,
            },
            status=status_code,
        )

    # Formulaire complet de documentation sur la fiche point
    form = GridObservationForm(request.POST, prop=prop)
    if form.is_valid():
        data = form.cleaned_data
        try:
            saved_obs, _ = save_grid_point_observation(
                actor=request.user,
                visit=visit,
                inspection_point=point,
                severity=data["severity"],
                expected_revision=data.get("expected_revision"),
                quick_mode=False,
                space=data.get("space"),
                note=data["note"],
                recommendation=data["recommendation"],
                internal_note=data["internal_note"],
                visibility=data["visibility"],
            )
        except SyncConflictError as exc:
            conflict_message = exc.messages[0] if exc.messages else str(exc)
            status_code = 409
        except ValidationError as exc:
            form.add_error(None, exc)
            status_code = 422
        else:
            feedback_message = (
                f"Enregistré ({SEVERITY_LABELS[saved_obs.severity]} · révision {saved_obs.revision})."
            )
            form = _grid_form_for_point(prop, saved_obs)
    else:
        status_code = 422

    visit.refresh_from_db()
    current_obs = saved_obs or (
        Observation.objects.select_related("space")
        .filter(
            visit=visit,
            inspection_point=point,
            component__isnull=True,
            equipment__isnull=True,
        )
        .first()
    )
    progress = _progress_context(request.user, visit)
    return render(
        request,
        "inspections/partials/point_observation_form.html",
        {
            "property": prop,
            "visit_obj": visit,
            "point": point,
            "observation": current_obs,
            "observation_severity_display": (
                SEVERITY_LABELS.get(current_obs.severity, current_obs.severity)
                if current_obs is not None
                else None
            ),
            "form": form,
            "is_locked": visit.status in _LOCKED_VISIT_STATUSES,
            "severity_options": SEVERITY_PILL_OPTIONS,
            "feedback_message": feedback_message,
            "conflict_message": conflict_message,
            "include_oob_progress": True,
            **progress,
        },
        status=status_code,
    )


@login_required
@require_POST
def visit_adhoc_observation_create_view(request: HttpRequest, visit_id) -> HttpResponse:
    """Crée une observation ponctuelle (hors code de grille BSI) rattachée à un espace/composante/équipement."""
    visit = get_authorized_visit_or_403(request.user, visit_id)
    _require_steward_visit_edit(request, visit)

    prop = visit.property
    if visit.status in _LOCKED_VISIT_STATUSES:
        return render(
            request,
            "inspections/partials/adhoc_observations_section.html",
            {
                "property": prop,
                "visit_obj": visit,
                "adhoc_observations": [],
                "adhoc_form": AdhocObservationForm(prop=prop),
                "has_adhoc_targets": True,
                "can_conduct_visit": False,
                "conflict_message": "Impossible d'ajouter un constat ponctuel sur une visite validée ou archivée.",
            },
            status=409,
        )

    form = AdhocObservationForm(request.POST, prop=prop)
    feedback_message = ""
    status_code = 200

    if form.is_valid():
        data = form.cleaned_data
        try:
            obs = create_observation(
                actor=request.user,
                prop=prop,
                visit=visit,
                inspection_point=None,
                space=data.get("space"),
                component=data.get("component"),
                equipment=data.get("equipment"),
                severity=data["severity"],
                title=data["title"],
                note=data["note"],
                recommendation=data["recommendation"],
                internal_note=data["internal_note"],
                visibility=data["visibility"],
            )
        except ValidationError as exc:
            form.add_error(None, exc)
            status_code = 422
        else:
            feedback_message = f"Constat ponctuel enregistré : {obs.title}."
            form = AdhocObservationForm(prop=prop)
    else:
        status_code = 422

    _, _, adhoc_observations = _build_grid_point_rows(
        user=request.user, visit=visit, previous_by_code={}
    )
    has_adhoc_targets = (
        prop.spaces.exists()
        or prop.components.filter(is_active=True).exists()
        or prop.equipments.exclude(operational_status="REPLACED").exists()
    )
    return render(
        request,
        "inspections/partials/adhoc_observations_section.html",
        {
            "property": prop,
            "visit_obj": visit,
            "adhoc_observations": adhoc_observations,
            "adhoc_form": form,
            "has_adhoc_targets": has_adhoc_targets,
            "can_conduct_visit": True,
            "feedback_message": feedback_message,
        },
        status=status_code,
    )


@login_required
@require_http_methods(["GET", "POST"])
def visit_observation_edit_view(request: HttpRequest, visit_id, observation_id) -> HttpResponse:
    """Édition contrôlée (expected_revision) d'une observation ponctuelle existante."""
    visit = get_authorized_visit_or_403(request.user, visit_id)
    _require_steward_visit_edit(request, visit)

    prop = visit.property
    obs = get_object_or_404(
        Observation.objects.select_related("space", "component", "equipment", "inspection_point"),
        pk=observation_id,
        visit=visit,
        property=prop,
    )
    if obs.inspection_point_id is not None:
        return redirect(
            "inspections:visit-point-detail",
            visit_id=visit.id,
            point_code=obs.inspection_point.code,
        )
    is_locked = visit.status in _LOCKED_VISIT_STATUSES
    feedback_message = ""
    conflict_message = ""
    status_code = 200

    if request.method == "POST":
        if is_locked:
            conflict_message = "Impossible de modifier un constat sur une visite validée ou archivée."
            status_code = 409
            form = AdhocObservationForm(request.POST, prop=prop)
        else:
            form = AdhocObservationForm(request.POST, prop=prop)
            if form.is_valid():
                data = form.cleaned_data
                expected_rev = data.get("expected_revision") or 0
                try:
                    obs = update_observation(
                        actor=request.user,
                        observation=obs,
                        expected_revision=expected_rev,
                        title=data["title"],
                        severity=data["severity"],
                        space=data.get("space"),
                        component=data.get("component"),
                        equipment=data.get("equipment"),
                        note=data["note"],
                        recommendation=data["recommendation"],
                        internal_note=data["internal_note"],
                        visibility=data["visibility"],
                    )
                except SyncConflictError as exc:
                    conflict_message = exc.messages[0] if exc.messages else str(exc)
                    status_code = 409
                except ValidationError as exc:
                    form.add_error(None, exc)
                    status_code = 422
                else:
                    feedback_message = f"Observation mise à jour (révision {obs.revision})."
                    form = AdhocObservationForm(
                        prop=prop,
                        initial={
                            "title": obs.title,
                            "severity": obs.severity,
                            "space": obs.space_id,
                            "component": obs.component_id,
                            "equipment": obs.equipment_id,
                            "note": obs.note,
                            "recommendation": obs.recommendation,
                            "internal_note": obs.internal_note,
                            "visibility": obs.visibility,
                            "expected_revision": obs.revision,
                        },
                    )
            else:
                status_code = 422
    else:
        form = AdhocObservationForm(
            prop=prop,
            initial={
                "title": obs.title,
                "severity": obs.severity,
                "space": obs.space_id,
                "component": obs.component_id,
                "equipment": obs.equipment_id,
                "note": obs.note,
                "recommendation": obs.recommendation,
                "internal_note": obs.internal_note,
                "visibility": obs.visibility,
                "expected_revision": obs.revision,
            },
        )

    return render(
        request,
        "inspections/observation_edit.html",
        {
            "property": prop,
            "visit_obj": visit,
            "observation": obs,
            "form": form,
            "is_locked": is_locked,
            "feedback_message": feedback_message,
            "conflict_message": conflict_message,
        },
        status=status_code,
    )


@login_required
@require_POST
def visit_profile_update_view(request: HttpRequest, visit_id) -> HttpResponse:
    """
    Édition contextualisée du profil D01–D13 depuis une visite active.
    Met à jour Property.active_feature_codes via update_property_profile_features()
    et rafraîchit en direct Section D (#section-module-points) + progression (#visit-progress-bar).
    """
    visit = get_authorized_visit_or_403(request.user, visit_id)
    _require_steward_visit_edit(request, visit)

    prop = visit.property
    if not has_property_permission(request.user, prop, PERM_EDIT_PROPERTY):
        raise PermissionDenied("Vous n'avez pas la permission de modifier le profil technique.")

    if visit.status in _LOCKED_VISIT_STATUSES:
        return render(
            request,
            "inspections/partials/visit_profile_panel.html",
            {
                "property": prop,
                "visit_obj": visit,
                "can_edit_profile": False,
                "conflict_message": "Impossible de modifier le profil D01–D13 depuis une visite validée ou archivée.",
                **_profile_panel_context(prop),
            },
            status=409,
        )

    form = PropertyProfileFeaturesForm(request.POST)
    if not form.is_valid():
        return render(
            request,
            "inspections/partials/visit_profile_panel.html",
            {
                "property": prop,
                "visit_obj": visit,
                "can_edit_profile": True,
                "conflict_message": "Sélection de codes D01–D13 invalide.",
                **_profile_panel_context(prop),
            },
            status=422,
        )

    update_property_profile_features(
        actor=request.user,
        prop=prop,
        feature_codes=form.cleaned_data["active_feature_codes"],
    )
    prop.refresh_from_db()

    previous_by_code = get_previous_visit_observations_by_point(
        visit=visit, include_internal_notes=True
    )
    _, module_point_rows, _ = _build_grid_point_rows(
        user=request.user, visit=visit, previous_by_code=previous_by_code
    )
    progress = _progress_context(request.user, visit)

    return render(
        request,
        "inspections/partials/visit_profile_panel.html",
        {
            "property": prop,
            "visit_obj": visit,
            "can_edit_profile": True,
            "can_conduct_visit": True,
            "is_locked": False,
            "severity_options": SEVERITY_PILL_OPTIONS,
            "module_point_rows": module_point_rows,
            "feedback_message": "Profil D01–D13 enregistré — modules de la visite actualisés.",
            "include_oob_updates": True,
            **_profile_panel_context(prop),
            **progress,
        },
        status=200,
    )
