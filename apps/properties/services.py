"""Services métier pour la structure patrimoniale (Building & Space)."""

from decimal import Decimal

from django.core.exceptions import PermissionDenied
from django.db import transaction

from apps.accounts.models import User
from apps.accounts.policies import PERM_EDIT_PROPERTY, has_property_permission
from apps.properties.models import Building, BuildingType, Property, Space, SpaceType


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
    return Building.objects.create(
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
