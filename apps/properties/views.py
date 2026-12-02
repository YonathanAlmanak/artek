"""Vues de l'Écran 2 — Propriété (onglets HTMX, variantes par rôle et anti-IDOR)."""

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_http_methods, require_POST

from apps.accounts.policies import (
    PERM_CONDUCT_VISIT,
    PERM_EDIT_PROPERTY,
    can_view_access_instructions,
    can_view_internal_notes,
    get_authorized_property_or_403,
    get_membership,
    has_property_permission,
    property_queryset_for_user,
)
from apps.core.models import GlobalRole, RoleCode
from apps.inspections.models import VisitStatus
from apps.inspections.policies import visit_queryset_for_user
from apps.inspections.presenters import list_authorized_visit_summaries
from apps.properties.catalog import PROPERTY_FEATURES_CATALOG
from apps.properties.forms import (
    BuildingCreateForm,
    ComponentCreateForm,
    EquipmentCreateForm,
    InternalNotesForm,
    PropertyProfileFeaturesForm,
    PropertyStoryOwnerForm,
    PropertyStoryStewardForm,
    SpaceCreateForm,
)
from apps.properties.models import Property
from apps.properties.services import (
    create_building,
    create_component,
    create_equipment,
    create_space,
    update_property_internal_notes,
    update_property_profile_features,
    update_property_story,
)
from apps.timeline.policies import activity_queryset_for_user

VALID_TABS = {
    "portrait",
    "visits",
    "structures",
    "components",
    "equipments",
    "profile",
    "timeline",
    "internal_notes",
}


def _property_quick_counters_context(user, prop: Property) -> dict:
    return {
        "buildings_count": prop.buildings.filter(is_active=True).count(),
        "components_count": prop.components.filter(is_active=True).count(),
        "equipments_count": prop.equipments.exclude(operational_status="REPLACED").count(),
        "visits_count": visit_queryset_for_user(user, prop).count(),
    }


def _can_edit_owner_story(user, prop: Property) -> bool:
    if has_property_permission(user, prop, PERM_EDIT_PROPERTY):
        return True
    membership = get_membership(user, prop)
    return membership is not None and membership.role.code == RoleCode.OWNER


def _build_tab_context(
    request: HttpRequest,
    prop: Property,
    tab_name: str,
    *,
    building_form=None,
    space_form=None,
    component_form=None,
    equipment_form=None,
    story_form=None,
    internal_notes_form=None,
    feedback_message: str = "",
) -> dict:
    user = request.user
    can_edit = has_property_permission(user, prop, PERM_EDIT_PROPERTY)
    can_conduct_visit = has_property_permission(user, prop, PERM_CONDUCT_VISIT)
    show_internal = can_view_internal_notes(user, prop)
    show_access = can_view_access_instructions(user, prop)
    can_edit_story = _can_edit_owner_story(user, prop)

    ctx: dict = {
        "property": prop,
        "active_tab": tab_name,
        "can_edit_property": can_edit,
        "can_conduct_visit": can_conduct_visit,
        "can_edit_story": can_edit_story,
        "show_internal_notes": show_internal,
        "show_access_instructions": show_access,
        "feedback_message": feedback_message,
    }

    if tab_name == "portrait":
        if story_form is None and can_edit_story:
            if can_edit:
                story_form = PropertyStoryStewardForm(
                    initial={
                        "story_roots": prop.story_roots,
                        "owner_attachment_concerns": prop.owner_attachment_concerns,
                        "owner_dreams_projects": prop.owner_dreams_projects,
                        "lifestyle_preferences": prop.lifestyle_preferences,
                        "access_instructions": prop.access_instructions,
                    }
                )
            else:
                story_form = PropertyStoryOwnerForm(
                    initial={
                        "story_roots": prop.story_roots,
                        "owner_dreams_projects": prop.owner_dreams_projects,
                    }
                )
        ctx.update(
            {
                "story_form": story_form,
                "access_instructions_value": prop.access_instructions if show_access else None,
                "internal_notes_value": prop.internal_notes if show_internal else None,
            }
        )
    elif tab_name == "visits":
        ctx["property_visits"] = list_authorized_visit_summaries(user, prop)
    elif tab_name == "structures":
        ctx.update(
            {
                "buildings": prop.buildings.prefetch_related("spaces").all(),
                "exterior_spaces": prop.spaces.filter(building__isnull=True),
                "building_form": building_form or (BuildingCreateForm() if can_edit else None),
                "space_form": space_form or (SpaceCreateForm(prop=prop) if can_edit else None),
            }
        )
    elif tab_name == "components":
        ctx.update(
            {
                "components": prop.components.select_related("building", "space").all(),
                "component_form": component_form or (ComponentCreateForm(prop=prop) if can_edit else None),
            }
        )
    elif tab_name == "equipments":
        ctx.update(
            {
                "equipments": prop.equipments.select_related("building", "space", "replaced_by").all(),
                "equipment_form": equipment_form or (EquipmentCreateForm(prop=prop) if can_edit else None),
            }
        )
    elif tab_name == "profile":
        active_set = set(prop.active_feature_codes or [])
        ctx.update(
            {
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
        )
    elif tab_name == "timeline":
        ctx["activity_logs"] = activity_queryset_for_user(user, prop)[:50]
    elif tab_name == "internal_notes":
        if not show_internal:
            raise PermissionDenied("Les notes internes Artefact sont confidentielles.")
        ctx["internal_notes_form"] = internal_notes_form or InternalNotesForm(
            initial={"internal_notes": prop.internal_notes}
        )

    return ctx


TAB_TEMPLATES = {
    "portrait": "properties/partials/tab_portrait.html",
    "visits": "properties/partials/tab_visits.html",
    "structures": "properties/partials/tab_structures.html",
    "components": "properties/partials/tab_components.html",
    "equipments": "properties/partials/tab_equipments.html",
    "profile": "properties/partials/tab_profile.html",
    "timeline": "properties/partials/tab_timeline.html",
    "internal_notes": "properties/partials/internal_notes.html",
}


@login_required
def property_list_view(request: HttpRequest) -> HttpResponse:
    """Liste uniquement les propriétés autorisées (interdit aux fournisseurs)."""
    if request.user.global_role == GlobalRole.CONTRACTOR and not request.user.is_superuser:
        raise PermissionDenied("Le répertoire des propriétés n'est pas accessible aux fournisseurs.")
    properties = property_queryset_for_user(request.user)
    return render(request, "properties/list.html", {"properties": properties})


@login_required
def property_detail_view(request: HttpRequest, property_id) -> HttpResponse:
    """Écran 2 — Dossier patrimonial vivant avec navigation par onglets HTMX."""
    prop = get_authorized_property_or_403(request.user, property_id, allow_contractor=False)
    tab_name = request.GET.get("tab", "portrait")
    if tab_name not in VALID_TABS:
        raise Http404("Onglet introuvable.")

    ctx = _build_tab_context(request, prop, tab_name)
    active_visit = (
        visit_queryset_for_user(request.user, prop)
        .filter(status=VisitStatus.IN_PROGRESS)
        .order_by("-visited_at", "-created_at")
        .first()
    )
    ctx.update(
        {
            "active_tab_template": TAB_TEMPLATES[tab_name],
            "active_visit": active_visit,
            **_property_quick_counters_context(request.user, prop),
        }
    )
    return render(request, "properties/detail.html", ctx)


@login_required
def property_tab_view(request: HttpRequest, property_id, tab_name: str) -> HttpResponse:
    """Fragment HTMX d'un onglet précis de l'Écran 2."""
    if tab_name not in VALID_TABS:
        raise Http404("Onglet introuvable.")
    prop = get_authorized_property_or_403(request.user, property_id, allow_contractor=False)
    ctx = _build_tab_context(request, prop, tab_name)
    return render(request, TAB_TEMPLATES[tab_name], ctx)


@login_required
@require_POST
def property_story_update_view(request: HttpRequest, property_id) -> HttpResponse:
    """Mise à jour du volet humain (Section A), bornée selon le rôle (Intendant vs Propriétaire)."""
    prop = get_authorized_property_or_403(request.user, property_id, allow_contractor=False)
    if not _can_edit_owner_story(request.user, prop):
        raise PermissionDenied("Vous ne pouvez pas modifier ce récit.")

    can_edit_all = has_property_permission(request.user, prop, PERM_EDIT_PROPERTY)
    form = PropertyStoryStewardForm(request.POST) if can_edit_all else PropertyStoryOwnerForm(request.POST)

    if not form.is_valid():
        ctx = _build_tab_context(request, prop, "portrait", story_form=form)
        return render(request, TAB_TEMPLATES["portrait"], ctx, status=422)

    data = form.cleaned_data
    update_property_story(
        actor=request.user,
        prop=prop,
        story_roots=data["story_roots"],
        owner_dreams_projects=data["owner_dreams_projects"],
        owner_attachment_concerns=data.get("owner_attachment_concerns") if can_edit_all else None,
        lifestyle_preferences=data.get("lifestyle_preferences") if can_edit_all else None,
        access_instructions=data.get("access_instructions") if can_edit_all else None,
    )
    ctx = _build_tab_context(
        request, prop, "portrait", feedback_message="Volet humain enregistré."
    )
    return render(request, TAB_TEMPLATES["portrait"], ctx)


def _handle_inventory_create(
    request: HttpRequest,
    property_id,
    *,
    form_class,
    form_kwarg_name: str,
    tab_name: str,
    service_fn,
    success_message: str,
    pass_prop_to_form: bool = False,
) -> HttpResponse:
    """Factorise le flux sécurisé de création d'un objet patrimonial en HTMX (HTTP 422 si invalide)."""
    prop = get_authorized_property_or_403(
        request.user, property_id, required_permission=PERM_EDIT_PROPERTY, allow_contractor=False
    )
    form = form_class(request.POST, prop=prop) if pass_prop_to_form else form_class(request.POST)
    if not form.is_valid():
        ctx = _build_tab_context(request, prop, tab_name, **{form_kwarg_name: form})
        return render(request, TAB_TEMPLATES[tab_name], ctx, status=422)

    try:
        service_fn(actor=request.user, prop=prop, **form.cleaned_data)
    except ValidationError as exc:
        form.add_error(None, exc)
        ctx = _build_tab_context(request, prop, tab_name, **{form_kwarg_name: form})
        return render(request, TAB_TEMPLATES[tab_name], ctx, status=422)

    ctx = _build_tab_context(request, prop, tab_name, feedback_message=success_message)
    ctx.update(
        {
            "include_oob_counters": True,
            **_property_quick_counters_context(request.user, prop),
        }
    )
    return render(request, TAB_TEMPLATES[tab_name], ctx)


@login_required
@require_POST
def building_create_view(request: HttpRequest, property_id) -> HttpResponse:
    return _handle_inventory_create(
        request,
        property_id,
        form_class=BuildingCreateForm,
        form_kwarg_name="building_form",
        tab_name="structures",
        service_fn=create_building,
        success_message="Bâtiment ajouté au dossier.",
    )


@login_required
@require_POST
def space_create_view(request: HttpRequest, property_id) -> HttpResponse:
    return _handle_inventory_create(
        request,
        property_id,
        form_class=SpaceCreateForm,
        form_kwarg_name="space_form",
        tab_name="structures",
        service_fn=create_space,
        success_message="Espace ajouté au dossier.",
        pass_prop_to_form=True,
    )


@login_required
@require_POST
def component_create_view(request: HttpRequest, property_id) -> HttpResponse:
    return _handle_inventory_create(
        request,
        property_id,
        form_class=ComponentCreateForm,
        form_kwarg_name="component_form",
        tab_name="components",
        service_fn=create_component,
        success_message="Composante ajoutée.",
        pass_prop_to_form=True,
    )


@login_required
@require_POST
def equipment_create_view(request: HttpRequest, property_id) -> HttpResponse:
    return _handle_inventory_create(
        request,
        property_id,
        form_class=EquipmentCreateForm,
        form_kwarg_name="equipment_form",
        tab_name="equipments",
        service_fn=create_equipment,
        success_message="Équipement ajouté.",
        pass_prop_to_form=True,
    )


@login_required
@require_POST
def property_profile_update_view(request: HttpRequest, property_id) -> HttpResponse:
    prop = get_authorized_property_or_403(
        request.user, property_id, required_permission=PERM_EDIT_PROPERTY, allow_contractor=False
    )
    form = PropertyProfileFeaturesForm(request.POST)
    if not form.is_valid():
        ctx = _build_tab_context(request, prop, "profile")
        return render(request, TAB_TEMPLATES["profile"], ctx, status=422)

    update_property_profile_features(
        actor=request.user,
        prop=prop,
        feature_codes=form.cleaned_data["active_feature_codes"],
    )
    ctx = _build_tab_context(
        request, prop, "profile", feedback_message="Profil technique D01–D13 enregistré."
    )
    return render(request, TAB_TEMPLATES["profile"], ctx)


@login_required
@require_http_methods(["GET", "POST"])
def property_internal_notes_partial(request: HttpRequest, property_id) -> HttpResponse:
    """Endpoint HTMX strictement réservé aux intendants Artefact (lecture et édition)."""
    prop = get_authorized_property_or_403(request.user, property_id, allow_contractor=False)
    if not can_view_internal_notes(request.user, prop):
        raise PermissionDenied("Les notes internes Artefact sont confidentielles.")

    if request.method == "POST":
        form = InternalNotesForm(request.POST)
        if not form.is_valid():
            ctx = _build_tab_context(request, prop, "internal_notes", internal_notes_form=form)
            return render(request, TAB_TEMPLATES["internal_notes"], ctx, status=422)
        update_property_internal_notes(
            actor=request.user,
            prop=prop,
            internal_notes=form.cleaned_data["internal_notes"],
        )
        ctx = _build_tab_context(
            request, prop, "internal_notes", feedback_message="Notes internes mises à jour."
        )
        return render(request, TAB_TEMPLATES["internal_notes"], ctx)

    ctx = _build_tab_context(request, prop, "internal_notes")
    return render(request, TAB_TEMPLATES["internal_notes"], ctx)
