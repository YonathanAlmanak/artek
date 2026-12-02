"""Tests TDD Cycle 2.2 — Component & Equipment (cycle de vie, replaced_by, PROTECT, inter-propriété)."""

from datetime import date

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError

from apps.accounts.models import PropertyMembership, User
from apps.accounts.services import seed_pilot_dossier
from apps.core.models import GlobalRole, RoleCode
from apps.properties.models import (
    BuildingType,
    Component,
    ComponentCategory,
    ComponentConditionStatus,
    Equipment,
    EquipmentCategory,
    EquipmentStatus,
    Property,
    SpaceType,
)
from apps.properties.services import (
    create_building,
    create_component,
    create_equipment,
    create_space,
    replace_equipment,
)


@pytest.fixture
def inventory_env(db):
    """Deux propriétés isolées avec bâtiments et espaces pour tester Component & Equipment."""
    pilot = seed_pilot_dossier()
    roles = pilot["roles"]

    steward = pilot["steward"]
    prop_a = pilot["property"]

    house_a = create_building(
        actor=steward, prop=prop_a, name="Résidence principale", building_type=BuildingType.MAIN_HOUSE
    )
    shed_a = create_building(
        actor=steward, prop=prop_a, name="Cabanon", building_type=BuildingType.SHED
    )
    mech_room_a = create_space(
        actor=steward,
        prop=prop_a,
        building=house_a,
        name="Salle mécanique",
        space_type=SpaceType.UTILITY_ROOM,
    )

    other_steward = User.objects.create_user(
        email="autre.intendant.c22@artec.local",
        first_name="Claire",
        last_name="Martin",
        global_role=GlobalRole.STEWARD,
    )
    prop_b = Property.objects.create(
        reference_code="P-0002-sutton-c22",
        name="Domaine de Sutton",
        address_line1="42 rang des Érables",
        municipality="Sutton",
    )
    PropertyMembership.objects.create(
        user=other_steward,
        property=prop_b,
        role=roles[RoleCode.STEWARD_LEAD],
    )
    house_b = create_building(
        actor=other_steward, prop=prop_b, name="Maison B", building_type=BuildingType.MAIN_HOUSE
    )
    mech_room_b = create_space(
        actor=other_steward,
        prop=prop_b,
        building=house_b,
        name="Salle mécanique B",
        space_type=SpaceType.UTILITY_ROOM,
    )

    return {
        **pilot,
        "house_a": house_a,
        "shed_a": shed_a,
        "mech_room_a": mech_room_a,
        "other_steward": other_steward,
        "prop_b": prop_b,
        "house_b": house_b,
        "mech_room_b": mech_room_b,
    }


@pytest.mark.django_db
def test_steward_creates_component_and_equipment_on_property(inventory_env):
    steward = inventory_env["steward"]
    prop_a = inventory_env["property"]
    house_a = inventory_env["house_a"]
    mech_room_a = inventory_env["mech_room_a"]

    roof = create_component(
        actor=steward,
        prop=prop_a,
        building=house_a,
        category=ComponentCategory.ROOFING,
        name="Toiture tôle versant Sud",
        material_specs="Tôle agrafée 26G",
        installed_year=2021,
        expected_lifespan_years=40,
        condition_status=ComponentConditionStatus.GOOD,
        linked_point_code="C07",
    )
    heater = create_equipment(
        actor=steward,
        prop=prop_a,
        building=house_a,
        space=mech_room_a,
        category=EquipmentCategory.WATER_HEATER,
        name="Chauffe-eau principal 60 gal",
        manufacturer="Giant",
        model_number="172ETE-3F7M",
        serial_number="SN-2015-991",
        manufactured_date=date(2015, 6, 1),
        installed_date=date(2015, 7, 15),
        warranty_expires_at=date(2021, 7, 15),
        maintenance_interval_months=12,
        next_service_due_at=date(2027, 5, 1),
        operational_status=EquipmentStatus.WATCH,
    )

    assert roof.property == prop_a
    assert roof.building == house_a
    assert roof.is_active is True
    assert heater.property == prop_a
    assert heater.space == mech_room_a
    assert heater.operational_status == EquipmentStatus.WATCH
    assert prop_a.components.count() == 1
    assert prop_a.equipments.count() == 1


@pytest.mark.django_db
def test_replace_equipment_chains_history_non_destructively(inventory_env):
    steward = inventory_env["steward"]
    prop_a = inventory_env["property"]
    house_a = inventory_env["house_a"]
    mech_room_a = inventory_env["mech_room_a"]

    old_heater = create_equipment(
        actor=steward,
        prop=prop_a,
        building=house_a,
        space=mech_room_a,
        category=EquipmentCategory.WATER_HEATER,
        name="Chauffe-eau 2015",
        manufacturer="Giant",
        manufactured_date=date(2015, 6, 1),
        operational_status=EquipmentStatus.FAULTY,
    )

    new_heater = replace_equipment(
        actor=steward,
        old_equipment=old_heater,
        name="Chauffe-eau 2026",
        manufacturer="Giant",
        model_number="172ETE-NEW",
        installed_date=date(2026, 12, 1),
        warranty_expires_at=date(2034, 12, 1),
        maintenance_interval_months=12,
        next_service_due_at=date(2027, 12, 1),
    )

    old_heater.refresh_from_db()
    assert old_heater.operational_status == EquipmentStatus.REPLACED
    assert old_heater.replaced_by == new_heater
    assert new_heater.property == prop_a
    assert new_heater.building == house_a
    assert new_heater.space == mech_room_a
    assert new_heater.operational_status == EquipmentStatus.OPERATIONAL
    assert new_heater.replaces == old_heater
    # L'historique de l'ancien appareil est intégralement préservé
    assert Equipment.objects.filter(property=prop_a).count() == 2

    # Impossible de remplacer deux fois un appareil déjà remplacé
    with pytest.raises(ValidationError):
        replace_equipment(
            actor=steward,
            old_equipment=old_heater,
            name="Chauffe-eau doublon",
        )


@pytest.mark.django_db
def test_unauthorized_roles_cannot_create_or_replace_components_or_equipment(inventory_env):
    steward = inventory_env["steward"]
    prop_a = inventory_env["property"]
    house_a = inventory_env["house_a"]
    existing_eq = create_equipment(
        actor=steward,
        prop=prop_a,
        building=house_a,
        category=EquipmentCategory.SUMP_PUMP,
        name="Pompe puisard",
    )

    for unauthorized in (
        inventory_env["owner"],
        inventory_env["contractor"],
        inventory_env["other_steward"],
    ):
        with pytest.raises(PermissionDenied):
            create_component(
                actor=unauthorized,
                prop=prop_a,
                category=ComponentCategory.FOUNDATION,
                name="Fondation",
            )
        with pytest.raises(PermissionDenied):
            create_equipment(
                actor=unauthorized,
                prop=prop_a,
                category=EquipmentCategory.HEAT_PUMP,
                name="Thermopompe",
            )
        with pytest.raises(PermissionDenied):
            replace_equipment(
                actor=unauthorized,
                old_equipment=existing_eq,
                name="Pompe piratée",
            )


@pytest.mark.django_db
def test_protect_prevents_deleting_parents_with_component_or_equipment(inventory_env):
    steward = inventory_env["steward"]
    prop_a = inventory_env["property"]
    house_a = inventory_env["house_a"]
    mech_room_a = inventory_env["mech_room_a"]

    create_component(
        actor=steward,
        prop=prop_a,
        building=house_a,
        space=mech_room_a,
        category=ComponentCategory.PLUMBING_LINES,
        name="Collecteur PEX principal",
    )
    create_equipment(
        actor=steward,
        prop=prop_a,
        building=house_a,
        space=mech_room_a,
        category=EquipmentCategory.WATER_HEATER,
        name="Chauffe-eau",
    )

    with pytest.raises(ProtectedError):
        mech_room_a.delete()
    with pytest.raises(ProtectedError):
        house_a.delete()
    with pytest.raises(ProtectedError):
        prop_a.delete()


@pytest.mark.django_db
def test_cross_property_and_building_space_mismatch_rejected_for_component_and_equipment(inventory_env):
    steward = inventory_env["steward"]
    other_steward = inventory_env["other_steward"]
    prop_a = inventory_env["property"]
    prop_b = inventory_env["prop_b"]
    house_a = inventory_env["house_a"]
    shed_a = inventory_env["shed_a"]
    mech_room_a = inventory_env["mech_room_a"]
    house_b = inventory_env["house_b"]
    mech_room_b = inventory_env["mech_room_b"]

    # 1. Component sur prop_a avec building de prop_b ou space de prop_b
    with pytest.raises(ValidationError):
        Component.objects.create(
            property=prop_a,
            building=house_b,
            category=ComponentCategory.ROOFING,
            name="Toiture croisée",
        )
    with pytest.raises(ValidationError):
        create_component(
            actor=steward,
            prop=prop_a,
            space=mech_room_b,
            category=ComponentCategory.FOUNDATION,
            name="Fondation croisée",
        )

    # 2. Component avec building=shed_a mais space appartenant à house_a
    with pytest.raises(ValidationError):
        Component.objects.create(
            property=prop_a,
            building=shed_a,
            space=mech_room_a,
            category=ComponentCategory.STRUCTURE,
            name="Incohérence bâtiment/espace",
        )

    # 3. Equipment sur prop_a avec building/space de prop_b ou bâtiment incohérent
    with pytest.raises(ValidationError):
        Equipment.objects.create(
            property=prop_a,
            building=house_b,
            category=EquipmentCategory.HEATING,
            name="Fournaise croisée",
        )
    with pytest.raises(ValidationError):
        Equipment.objects.create(
            property=prop_a,
            building=shed_a,
            space=mech_room_a,
            category=EquipmentCategory.WATER_HEATER,
            name="Appareil incohérent",
        )

    # 4. Equipment.replaced_by pointant vers un appareil d'une autre propriété
    eq_a = create_equipment(
        actor=steward,
        prop=prop_a,
        building=house_a,
        category=EquipmentCategory.WOOD_STOVE,
        name="Poêle A",
    )
    eq_b = create_equipment(
        actor=other_steward,
        prop=prop_b,
        building=house_b,
        category=EquipmentCategory.WOOD_STOVE,
        name="Poêle B",
    )
    eq_a.replaced_by = eq_b
    with pytest.raises(ValidationError):
        eq_a.save()


@pytest.mark.django_db
def test_equipment_self_replacement_and_postgres_check_constraints(inventory_env):
    steward = inventory_env["steward"]
    prop_a = inventory_env["property"]
    eq = create_equipment(
        actor=steward,
        prop=prop_a,
        category=EquipmentCategory.HRV_VENTILATION,
        name="VRC Venmar",
    )

    # Auto-remplacement bloqué en ORM (ValidationError) et en PostgreSQL (IntegrityError)
    eq.replaced_by = eq
    with pytest.raises(ValidationError):
        eq.save()
    with pytest.raises(IntegrityError), transaction.atomic():
        Equipment.objects.filter(pk=eq.pk).update(replaced_by=eq)

    # Durées positives imposées par CheckConstraint PostgreSQL
    with pytest.raises(IntegrityError), transaction.atomic():
        Component.objects.create(
            property=prop_a,
            category=ComponentCategory.ROOFING,
            name="Toiture durée zéro",
            expected_lifespan_years=0,
        )
    with pytest.raises(IntegrityError), transaction.atomic():
        Equipment.objects.create(
            property=prop_a,
            category=EquipmentCategory.WATER_HEATER,
            name="Chauffe-eau intervalle zéro",
            maintenance_interval_months=0,
        )
