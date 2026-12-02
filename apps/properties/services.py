"""Services métier pour le dossier patrimonial (Building, Space, Component, Equipment)."""

from datetime import date
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.accounts.models import User
from apps.accounts.policies import (
    PERM_EDIT_PROPERTY,
    can_view_internal_notes,
    get_membership,
    has_property_permission,
)
from apps.core.models import RoleCode, VisibilityLevel
from apps.properties.catalog import PROPERTY_FEATURES_CATALOG, VALID_FEATURE_CODES
from apps.properties.models import (
    Building,
    BuildingType,
    Component,
    ComponentConditionStatus,
    Equipment,
    EquipmentStatus,
    Property,
    Space,
    SpaceType,
)
from apps.timeline.models import ActivityEventType
from apps.timeline.services import record_activity


def _require_property_edit_permission(actor: User, prop: Property) -> None:
    if not has_property_permission(actor, prop, PERM_EDIT_PROPERTY):
        raise PermissionDenied("Vous n'avez pas la permission de modifier cette propriété.")


@transaction.atomic
def create_building(
    *,
    actor: User,
    prop: Property,
    name: str,
    building_type: str = BuildingType.MAIN_HOUSE,
    year_built: int | None = None,
    floors_count: int | None = None,
    has_basement: bool = False,
    has_crawlspace: bool = False,
    footprint_sqm: Decimal | None = None,
    description: str = "",
) -> Building:
    """Crée un bâtiment rattaché à une propriété après vérification RBAC."""
    _require_property_edit_permission(actor, prop)
    building = Building.objects.create(
        property=prop,
        name=name,
        building_type=building_type,
        year_built=year_built,
        floors_count=floors_count,
        has_basement=has_basement,
        has_crawlspace=has_crawlspace,
        footprint_sqm=footprint_sqm,
        description=description,
    )
    record_activity(
        prop=prop,
        actor=actor,
        event_type=ActivityEventType.BUILDING_ADDED,
        target_object=building,
        summary=f"Bâtiment ajouté : {building.name}",
        visibility=VisibilityLevel.OWNER_VISIBLE,
        payload={"building_type": building.building_type},
    )
    return building


@transaction.atomic
def archive_building(*, actor: User, building: Building) -> Building:
    """Archive un bâtiment (is_active=False) sans détruire son historique."""
    _require_property_edit_permission(actor, building.property)
    if building.is_active:
        building.is_active = False
        building.save(update_fields=["is_active", "updated_at"])
    return building


@transaction.atomic
def create_space(
    *,
    actor: User,
    prop: Property,
    name: str,
    space_type: str = SpaceType.INTERIOR_ROOM,
    building: Building | None = None,
    parent_space: Space | None = None,
    floor_level: str = "",
    notes: str = "",
) -> Space:
    """Crée un espace après vérification RBAC et contrôle strict d'intégrité inter-propriété."""
    _require_property_edit_permission(actor, prop)
    return Space.objects.create(
        property=prop,
        building=building,
        parent_space=parent_space,
        name=name,
        space_type=space_type,
        floor_level=floor_level,
        notes=notes,
    )


@transaction.atomic
def create_component(
    *,
    actor: User,
    prop: Property,
    category: str,
    name: str,
    building: Building | None = None,
    space: Space | None = None,
    material_specs: str = "",
    installed_year: int | None = None,
    expected_lifespan_years: int | None = None,
    condition_status: str = ComponentConditionStatus.UNKNOWN,
    linked_point_code: str = "",
) -> Component:
    """Crée une composante physique après contrôle RBAC et cohérence inter-propriété."""
    _require_property_edit_permission(actor, prop)
    component = Component.objects.create(
        property=prop,
        building=building,
        space=space,
        category=category,
        name=name,
        material_specs=material_specs,
        installed_year=installed_year,
        expected_lifespan_years=expected_lifespan_years,
        condition_status=condition_status,
        linked_point_code=linked_point_code,
    )
    record_activity(
        prop=prop,
        actor=actor,
        event_type=ActivityEventType.COMPONENT_ADDED,
        target_object=component,
        summary=f"Composante ajoutée : {component.name}",
        visibility=VisibilityLevel.OWNER_VISIBLE,
        payload={"category": component.category},
    )
    return component


@transaction.atomic
def create_equipment(
    *,
    actor: User,
    prop: Property,
    category: str,
    name: str,
    building: Building | None = None,
    space: Space | None = None,
    manufacturer: str = "",
    model_number: str = "",
    serial_number: str = "",
    manufactured_date: date | None = None,
    installed_date: date | None = None,
    warranty_expires_at: date | None = None,
    maintenance_interval_months: int | None = None,
    next_service_due_at: date | None = None,
    operational_status: str = EquipmentStatus.OPERATIONAL,
) -> Equipment:
    """Crée un équipement technique rattaché à une propriété après contrôle RBAC."""
    _require_property_edit_permission(actor, prop)
    equipment = Equipment.objects.create(
        property=prop,
        building=building,
        space=space,
        category=category,
        name=name,
        manufacturer=manufacturer,
        model_number=model_number,
        serial_number=serial_number,
        manufactured_date=manufactured_date,
        installed_date=installed_date,
        warranty_expires_at=warranty_expires_at,
        maintenance_interval_months=maintenance_interval_months,
        next_service_due_at=next_service_due_at,
        operational_status=operational_status,
    )
    record_activity(
        prop=prop,
        actor=actor,
        event_type=ActivityEventType.EQUIPMENT_ADDED,
        target_object=equipment,
        summary=f"Équipement ajouté : {equipment.name}",
        visibility=VisibilityLevel.OWNER_VISIBLE,
        payload={"category": equipment.category},
    )
    return equipment


@transaction.atomic
def replace_equipment(
    *,
    actor: User,
    old_equipment: Equipment,
    name: str,
    manufacturer: str = "",
    model_number: str = "",
    serial_number: str = "",
    manufactured_date: date | None = None,
    installed_date: date | None = None,
    warranty_expires_at: date | None = None,
    maintenance_interval_months: int | None = None,
    next_service_due_at: date | None = None,
) -> Equipment:
    """
    Remplace un équipement sans détruire son historique :
    crée le nouvel appareil dans le même emplacement et chaîne l'ancien via replaced_by.
    """
    _require_property_edit_permission(actor, old_equipment.property)
    if (
        old_equipment.replaced_by_id is not None
        or old_equipment.operational_status == EquipmentStatus.REPLACED
    ):
        raise ValidationError("Cet équipement a déjà été remplacé.")

    new_equipment = Equipment.objects.create(
        property=old_equipment.property,
        building=old_equipment.building,
        space=old_equipment.space,
        category=old_equipment.category,
        name=name,
        manufacturer=manufacturer,
        model_number=model_number,
        serial_number=serial_number,
        manufactured_date=manufactured_date,
        installed_date=installed_date,
        warranty_expires_at=warranty_expires_at,
        maintenance_interval_months=maintenance_interval_months,
        next_service_due_at=next_service_due_at,
        operational_status=EquipmentStatus.OPERATIONAL,
    )
    old_equipment.operational_status = EquipmentStatus.REPLACED
    old_equipment.replaced_by = new_equipment
    old_equipment.save(update_fields=["operational_status", "replaced_by", "updated_at"])

    record_activity(
        prop=old_equipment.property,
        actor=actor,
        event_type=ActivityEventType.EQUIPMENT_REPLACED,
        target_object=new_equipment,
        summary=f"Équipement remplacé : {old_equipment.name} → {new_equipment.name}",
        visibility=VisibilityLevel.OWNER_VISIBLE,
        payload={
            "replaced_equipment_id": str(old_equipment.id),
            "new_equipment_id": str(new_equipment.id),
        },
    )
    return new_equipment


@transaction.atomic
def update_property_story(
    *,
    actor: User,
    prop: Property,
    story_roots: str,
    owner_dreams_projects: str,
    owner_attachment_concerns: str | None = None,
    lifestyle_preferences: str | None = None,
    access_instructions: str | None = None,
) -> Property:
    """
    Met à jour la Section A (volet humain).
    - Intendant / Admin : tous les champs de la Section A + consignes d'accès.
    - Propriétaire (role=OWNER) : uniquement story_roots et owner_dreams_projects.
    - Occupant lecture seule / Fournisseur : interdit (PermissionDenied).
    """
    if has_property_permission(actor, prop, PERM_EDIT_PROPERTY):
        prop.story_roots = story_roots
        prop.owner_dreams_projects = owner_dreams_projects
        if owner_attachment_concerns is not None:
            prop.owner_attachment_concerns = owner_attachment_concerns
        if lifestyle_preferences is not None:
            prop.lifestyle_preferences = lifestyle_preferences
        if access_instructions is not None:
            prop.access_instructions = access_instructions
        prop.save(
            update_fields=[
                "story_roots",
                "owner_dreams_projects",
                "owner_attachment_concerns",
                "lifestyle_preferences",
                "access_instructions",
                "updated_at",
            ]
        )
        return prop

    membership = get_membership(actor, prop)
    if membership is not None and membership.role.code == RoleCode.OWNER:
        prop.story_roots = story_roots
        prop.owner_dreams_projects = owner_dreams_projects
        prop.save(update_fields=["story_roots", "owner_dreams_projects", "updated_at"])
        return prop

    raise PermissionDenied("Vous n'êtes pas autorisé à modifier le récit de cette propriété.")


@transaction.atomic
def update_property_profile_features(
    *,
    actor: User,
    prop: Property,
    feature_codes: list[str],
) -> Property:
    """Met à jour les caractéristiques techniques actives (D01-D13) de la propriété."""
    _require_property_edit_permission(actor, prop)
    invalid_codes = [c for c in feature_codes if c not in VALID_FEATURE_CODES]
    if invalid_codes:
        raise ValidationError(f"Codes de caractéristiques invalides : {', '.join(invalid_codes)}")

    selected = set(feature_codes)
    ordered_codes = [f.code for f in PROPERTY_FEATURES_CATALOG if f.code in selected]
    prop.active_feature_codes = ordered_codes
    prop.save(update_fields=["active_feature_codes", "updated_at"])
    return prop


@transaction.atomic
def update_property_internal_notes(
    *,
    actor: User,
    prop: Property,
    internal_notes: str,
) -> Property:
    """Met à jour les notes internes confidentielles (intendant / admin uniquement)."""
    if not (can_view_internal_notes(actor, prop) and has_property_permission(actor, prop, PERM_EDIT_PROPERTY)):
        raise PermissionDenied("Accès refusé aux notes internes Artefact.")
    prop.internal_notes = internal_notes
    prop.save(update_fields=["internal_notes", "updated_at"])
    record_activity(
        prop=prop,
        actor=actor,
        event_type=ActivityEventType.OBSERVATION_FLAGGED,
        target_object=prop,
        summary="Notes internes Artefact mises à jour.",
        visibility=VisibilityLevel.INTERNAL_ONLY,
    )
    return prop
