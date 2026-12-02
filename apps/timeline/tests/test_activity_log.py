"""Tests TDD Cycle 2.3 — ActivityLog append-only, trigger PostgreSQL, visibilité et cohérence inter-propriété."""

from datetime import date

import pytest
from django.core.exceptions import ValidationError
from django.db import DatabaseError, connection, transaction
from django.db.models.deletion import ProtectedError

from apps.accounts.models import PropertyMembership, User
from apps.accounts.services import seed_pilot_dossier
from apps.core.models import GlobalRole, RoleCode, VisibilityLevel
from apps.properties.models import BuildingType, EquipmentCategory, Property
from apps.properties.services import create_building, create_equipment, replace_equipment
from apps.timeline.models import (
    ActivityEventType,
    ActivityLog,
    ImmutableActivityLogError,
)
from apps.timeline.policies import activity_queryset_for_user
from apps.timeline.services import record_activity


@pytest.fixture
def timeline_env(db):
    """Dossier pilote (P-0001) + seconde propriété isolée (P-0002) pour tester ActivityLog."""
    pilot = seed_pilot_dossier()
    roles = pilot["roles"]

    other_steward = User.objects.create_user(
        email="autre.intendant.c23@artec.local",
        first_name="Claire",
        last_name="Martin",
        global_role=GlobalRole.STEWARD,
    )
    other_owner = User.objects.create_user(
        email="autre.prop.c23@artec.local",
        first_name="Luc",
        last_name="Bouchard",
        global_role=GlobalRole.OWNER,
    )
    prop_b = Property.objects.create(
        reference_code="P-0002-sutton-c23",
        name="Domaine de Sutton",
        address_line1="42 rang des Érables",
        municipality="Sutton",
    )
    PropertyMembership.objects.create(
        user=other_steward, property=prop_b, role=roles[RoleCode.STEWARD_LEAD]
    )
    PropertyMembership.objects.create(
        user=other_owner, property=prop_b, role=roles[RoleCode.OWNER]
    )

    return {
        **pilot,
        "other_steward": other_steward,
        "other_owner": other_owner,
        "prop_b": prop_b,
    }


@pytest.mark.django_db
def test_record_activity_creates_chronological_entry_and_replace_equipment_logs_automatically(
    timeline_env,
):
    steward = timeline_env["steward"]
    prop_a = timeline_env["property"]

    house = create_building(
        actor=steward,
        prop=prop_a,
        name="Résidence principale",
        building_type=BuildingType.MAIN_HOUSE,
    )
    entry = record_activity(
        prop=prop_a,
        actor=steward,
        event_type=ActivityEventType.BUILDING_ADDED,
        target_object=house,
        summary="Bâtiment principal ajouté au dossier patrimonial.",
        visibility=VisibilityLevel.OWNER_VISIBLE,
        payload={"building_type": BuildingType.MAIN_HOUSE},
    )

    assert entry.property == prop_a
    assert entry.actor == steward
    assert entry.target_model == "Building"
    assert entry.target_object_id == house.id
    assert entry.visibility == VisibilityLevel.OWNER_VISIBLE

    # Le remplacement d'un équipement journalise automatiquement EQUIPMENT_REPLACED
    old_heater = create_equipment(
        actor=steward,
        prop=prop_a,
        building=house,
        category=EquipmentCategory.WATER_HEATER,
        name="Chauffe-eau 2015",
    )
    new_heater = replace_equipment(
        actor=steward,
        old_equipment=old_heater,
        name="Chauffe-eau 2026",
        installed_date=date(2026, 12, 2),
    )

    replace_log = ActivityLog.objects.filter(
        property=prop_a,
        event_type=ActivityEventType.EQUIPMENT_REPLACED,
    ).first()
    assert replace_log is not None
    assert replace_log.target_model == "Equipment"
    assert replace_log.target_object_id == new_heater.id
    assert replace_log.payload["replaced_equipment_id"] == str(old_heater.id)
    assert replace_log.visibility == VisibilityLevel.OWNER_VISIBLE


@pytest.mark.django_db
def test_activity_log_is_strictly_append_only_at_model_queryset_and_postgres_levels(timeline_env):
    steward = timeline_env["steward"]
    prop_a = timeline_env["property"]

    entry = record_activity(
        prop=prop_a,
        actor=steward,
        event_type=ActivityEventType.PROPERTY_CREATED,
        target_object=prop_a,
        summary="Initialisation du dossier patrimonial.",
        visibility=VisibilityLevel.OWNER_VISIBLE,
    )

    # 1. Interdiction de modifier ou supprimer via le modèle Django
    entry.summary = "Tentative de falsification"
    with pytest.raises(ImmutableActivityLogError):
        entry.save()

    with pytest.raises(ImmutableActivityLogError):
        entry.delete()

    # 2. Interdiction via QuerySet.update() et QuerySet.delete()
    with pytest.raises(ImmutableActivityLogError):
        ActivityLog.objects.filter(pk=entry.pk).update(summary="Falsification bulk")

    with pytest.raises(ImmutableActivityLogError):
        ActivityLog.objects.filter(pk=entry.pk).delete()

    # 3. Interdiction jusque dans PostgreSQL via SQL brut (trigger BEFORE UPDATE OR DELETE)
    with pytest.raises(DatabaseError), transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE timeline_activitylog SET summary = %s WHERE id = %s",
                ["Falsification SQL brute", str(entry.id)],
            )

    with pytest.raises(DatabaseError), transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(
                "DELETE FROM timeline_activitylog WHERE id = %s",
                [str(entry.id)],
            )

    # 4. Impossible de supprimer la propriété si elle a des logs (PROTECT)
    with pytest.raises(ProtectedError):
        prop_a.delete()

    # L'entrée d'origine est intacte
    fresh = ActivityLog.objects.get(pk=entry.pk)
    assert fresh.summary == "Initialisation du dossier patrimonial."


@pytest.mark.django_db
def test_activity_queryset_enforces_visibility_and_property_isolation_by_role(timeline_env):
    steward = timeline_env["steward"]
    owner = timeline_env["owner"]
    contractor = timeline_env["contractor"]
    other_steward = timeline_env["other_steward"]
    other_owner = timeline_env["other_owner"]
    prop_a = timeline_env["property"]
    prop_b = timeline_env["prop_b"]

    internal_a = record_activity(
        prop=prop_a,
        actor=steward,
        event_type=ActivityEventType.OBSERVATION_FLAGGED,
        target_object=prop_a,
        summary="Note interne confidentielle Artefact",
        visibility=VisibilityLevel.INTERNAL_ONLY,
    )
    owner_a = record_activity(
        prop=prop_a,
        actor=steward,
        event_type=ActivityEventType.VISIT_VALIDATED,
        target_object=prop_a,
        summary="Visite BSI validée et partagée",
        visibility=VisibilityLevel.OWNER_VISIBLE,
    )
    contractor_a = record_activity(
        prop=prop_a,
        actor=steward,
        event_type=ActivityEventType.INTERVENTION_CREATED,
        target_object=prop_a,
        summary="Intervention plomberie planifiée",
        visibility=VisibilityLevel.CONTRACTOR_SHARED,
    )
    owner_b = record_activity(
        prop=prop_b,
        actor=other_steward,
        event_type=ActivityEventType.PROPERTY_CREATED,
        target_object=prop_b,
        summary="Événement privé propriété B",
        visibility=VisibilityLevel.OWNER_VISIBLE,
    )

    # Intendant de A : voit tout sur A (y compris INTERNAL_ONLY), rien sur B
    steward_ids = set(activity_queryset_for_user(steward, prop_a).values_list("id", flat=True))
    assert steward_ids == {internal_a.id, owner_a.id, contractor_a.id}
    assert not activity_queryset_for_user(steward, prop_b).exists()

    # Propriétaire de A : voit OWNER_VISIBLE et CONTRACTOR_SHARED sur A, JAMAIS INTERNAL_ONLY ni B
    owner_ids = set(activity_queryset_for_user(owner, prop_a).values_list("id", flat=True))
    assert owner_ids == {owner_a.id, contractor_a.id}
    assert internal_a.id not in owner_ids
    assert not activity_queryset_for_user(owner, prop_b).exists()

    # Fournisseur sur A : voit uniquement CONTRACTOR_SHARED sur A, JAMAIS INTERNAL_ONLY ni OWNER_VISIBLE
    contractor_ids = set(activity_queryset_for_user(contractor, prop_a).values_list("id", flat=True))
    assert contractor_ids == {contractor_a.id}
    assert internal_a.id not in contractor_ids
    assert owner_a.id not in contractor_ids

    # Autre propriétaire / intendant sur B : aucune fuite depuis A
    assert set(activity_queryset_for_user(other_owner, prop_b).values_list("id", flat=True)) == {
        owner_b.id
    }
    assert not activity_queryset_for_user(other_owner, prop_a).exists()
    assert not activity_queryset_for_user(other_steward, prop_a).exists()


@pytest.mark.django_db
def test_record_activity_rejects_cross_property_target_object(timeline_env):
    steward = timeline_env["steward"]
    other_steward = timeline_env["other_steward"]
    prop_a = timeline_env["property"]
    prop_b = timeline_env["prop_b"]

    house_b = create_building(
        actor=other_steward,
        prop=prop_b,
        name="Maison B",
        building_type=BuildingType.MAIN_HOUSE,
    )

    # Impossible d'enregistrer sur prop_a un événement ciblant un bâtiment de prop_b (ou prop_b elle-même)
    with pytest.raises(ValidationError):
        record_activity(
            prop=prop_a,
            actor=steward,
            event_type=ActivityEventType.BUILDING_ADDED,
            target_object=house_b,
            summary="Tentative de lien inter-propriété",
            visibility=VisibilityLevel.OWNER_VISIBLE,
        )

    with pytest.raises(ValidationError):
        record_activity(
            prop=prop_a,
            actor=steward,
            event_type=ActivityEventType.PROPERTY_CREATED,
            target_object=prop_b,
            summary="Tentative de cible sur une autre propriété",
            visibility=VisibilityLevel.OWNER_VISIBLE,
        )
