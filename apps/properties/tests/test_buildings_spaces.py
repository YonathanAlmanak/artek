"""Tests TDD Cycle 2.1 — Building & Space (structure, PROTECT, anti-manipulation inter-propriété)."""

from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError

from apps.accounts.models import PropertyMembership, User
from apps.accounts.services import seed_pilot_dossier
from apps.core.models import GlobalRole, RoleCode
from apps.properties.models import Building, BuildingType, Property, Space, SpaceType
from apps.properties.services import archive_building, create_building, create_space


@pytest.fixture
def two_properties_env(db):
    """Dossier pilote fictif (P-0001) + seconde propriété isolée (P-0002)."""
    pilot = seed_pilot_dossier()
    roles = pilot["roles"]

    other_steward = User.objects.create_user(
        email="autre.intendant@artec.local",
        first_name="Claire",
        last_name="Martin",
        global_role=GlobalRole.STEWARD,
    )
    other_property = Property.objects.create(
        reference_code="P-0002-sutton",
        name="Domaine de Sutton",
        address_line1="42 rang des Érables",
        municipality="Sutton",
    )
    PropertyMembership.objects.create(
        user=other_steward,
        property=other_property,
        role=roles[RoleCode.STEWARD_LEAD],
    )

    return {
        **pilot,
        "other_steward": other_steward,
        "other_property": other_property,
    }


@pytest.mark.django_db
def test_steward_creates_building_and_hierarchical_or_exterior_spaces(two_properties_env):
    steward = two_properties_env["steward"]
    prop = two_properties_env["property"]

    main_house = create_building(
        actor=steward,
        prop=prop,
        name="Résidence principale",
        building_type=BuildingType.MAIN_HOUSE,
        year_built=1978,
        floors_count=2,
        has_crawlspace=True,
        footprint_sqm=Decimal("115.50"),
    )
    crawlspace = create_space(
        actor=steward,
        prop=prop,
        building=main_house,
        name="Vide sanitaire",
        space_type=SpaceType.CRAWLSPACE,
        floor_level="SOUS-SOL",
    )
    utility_corner = create_space(
        actor=steward,
        prop=prop,
        building=main_house,
        parent_space=crawlspace,
        name="Coin pompe & arrivée d'eau",
        space_type=SpaceType.UTILITY_ROOM,
    )
    septic_zone = create_space(
        actor=steward,
        prop=prop,
        building=None,
        name="Champ d'épuration Est",
        space_type=SpaceType.EXTERIOR_ZONE,
        floor_level="EXTERIEUR",
    )

    assert main_house.property == prop
    assert main_house.is_active is True
    assert crawlspace.building == main_house
    assert utility_corner.parent_space == crawlspace
    assert septic_zone.building is None
    assert prop.buildings.count() == 1
    assert prop.spaces.count() == 3


@pytest.mark.django_db
def test_owner_contractor_and_unassigned_steward_cannot_mutate_buildings_or_spaces(two_properties_env):
    prop = two_properties_env["property"]
    steward = two_properties_env["steward"]
    owner = two_properties_env["owner"]
    contractor = two_properties_env["contractor"]
    other_steward = two_properties_env["other_steward"]

    building = create_building(
        actor=steward,
        prop=prop,
        name="Cabanon bois",
        building_type=BuildingType.SHED,
    )

    for unauthorized_user in (owner, contractor, other_steward):
        with pytest.raises(PermissionDenied):
            create_building(
                actor=unauthorized_user,
                prop=prop,
                name="Bâtiment non autorisé",
                building_type=BuildingType.GARAGE,
            )
        with pytest.raises(PermissionDenied):
            create_space(
                actor=unauthorized_user,
                prop=prop,
                building=building,
                name="Espace non autorisé",
                space_type=SpaceType.INTERIOR_ROOM,
            )
        with pytest.raises(PermissionDenied):
            archive_building(actor=unauthorized_user, building=building)


@pytest.mark.django_db
def test_protect_prevents_deleting_property_building_or_parent_space_with_children(two_properties_env):
    steward = two_properties_env["steward"]
    prop = two_properties_env["property"]

    building = create_building(
        actor=steward,
        prop=prop,
        name="Résidence principale",
        building_type=BuildingType.MAIN_HOUSE,
    )
    basement = create_space(
        actor=steward,
        prop=prop,
        building=building,
        name="Sous-sol",
        space_type=SpaceType.BASEMENT,
    )
    create_space(
        actor=steward,
        prop=prop,
        building=building,
        parent_space=basement,
        name="Salle mécanique",
        space_type=SpaceType.UTILITY_ROOM,
    )

    with pytest.raises(ProtectedError):
        prop.delete()
    with pytest.raises(ProtectedError):
        building.delete()
    with pytest.raises(ProtectedError):
        basement.delete()

    # Archivage patrimonial non destructif autorisé pour l'intendant
    archived = archive_building(actor=steward, building=building)
    assert archived.is_active is False
    assert Building.objects.filter(pk=building.pk).exists()
    assert Space.objects.filter(building=building).count() == 2


@pytest.mark.django_db
def test_cross_property_space_linking_rejected_at_orm_and_service_levels(two_properties_env):
    steward = two_properties_env["steward"]
    other_steward = two_properties_env["other_steward"]
    prop_a = two_properties_env["property"]
    prop_b = two_properties_env["other_property"]

    building_a = create_building(
        actor=steward, prop=prop_a, name="Maison A", building_type=BuildingType.MAIN_HOUSE
    )
    shed_a = create_building(
        actor=steward, prop=prop_a, name="Cabanon A", building_type=BuildingType.SHED
    )
    building_b = create_building(
        actor=other_steward, prop=prop_b, name="Maison B", building_type=BuildingType.MAIN_HOUSE
    )
    space_b = create_space(
        actor=other_steward,
        prop=prop_b,
        building=building_b,
        name="Entretoit B",
        space_type=SpaceType.ATTIC,
    )
    space_in_main_a = create_space(
        actor=steward,
        prop=prop_a,
        building=building_a,
        name="Sous-sol A",
        space_type=SpaceType.BASEMENT,
    )

    # 1. Impossible de rattacher un Space de prop_a à un Building de prop_b (service & ORM direct)
    with pytest.raises(ValidationError):
        create_space(
            actor=steward,
            prop=prop_a,
            building=building_b,
            name="Espace piraté",
            space_type=SpaceType.INTERIOR_ROOM,
        )
    with pytest.raises(ValidationError):
        Space.objects.create(
            property=prop_a,
            building=building_b,
            name="Espace ORM direct croisé",
            space_type=SpaceType.INTERIOR_ROOM,
        )

    # 2. Impossible de rattacher un Space de prop_a à un parent_space de prop_b
    with pytest.raises(ValidationError):
        Space.objects.create(
            property=prop_a,
            building=None,
            parent_space=space_b,
            name="Sous-espace croisé",
            space_type=SpaceType.EXTERIOR_ZONE,
        )

    # 3. Impossible de rattacher un Space de shed_a à un parent_space situé dans building_a
    with pytest.raises(ValidationError):
        Space.objects.create(
            property=prop_a,
            building=shed_a,
            parent_space=space_in_main_a,
            name="Incohérence bâtiment parent",
            space_type=SpaceType.INTERIOR_ROOM,
        )


@pytest.mark.django_db
def test_space_cannot_be_its_own_parent_in_orm_and_postgres(two_properties_env):
    steward = two_properties_env["steward"]
    prop = two_properties_env["property"]
    space = create_space(
        actor=steward,
        prop=prop,
        building=None,
        name="Terrain Nord",
        space_type=SpaceType.EXTERIOR_ZONE,
    )

    # Bloqué par la validation modèle
    space.parent_space = space
    with pytest.raises(ValidationError):
        space.save()

    # Bloqué même en contournant save() via QuerySet.update() grâce au CheckConstraint PostgreSQL
    with pytest.raises(IntegrityError):
        Space.objects.filter(pk=space.pk).update(parent_space=space)


@pytest.mark.django_db
def test_building_postgres_check_constraints_reject_invalid_numbers(two_properties_env):
    prop = two_properties_env["property"]

    with pytest.raises(IntegrityError), transaction.atomic():
        Building.objects.create(
            property=prop,
            name="Bâtiment surface nulle",
            building_type=BuildingType.SHED,
            footprint_sqm=Decimal("0.00"),
        )

    with pytest.raises(IntegrityError), transaction.atomic():
        Building.objects.create(
            property=prop,
            name="Bâtiment zéro étage",
            building_type=BuildingType.SHED,
            floors_count=0,
        )
