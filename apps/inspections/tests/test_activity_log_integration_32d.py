"""Tests TDD comportementaux RED — Sous-cycle 3.2D : Intégration ActivityLog (données isolées)."""

import uuid
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.core.exceptions import PermissionDenied
from django.db import DatabaseError, connection, transaction
from django.utils import timezone

from apps.accounts.models import PropertyMembership, User
from apps.accounts.services import seed_default_roles
from apps.core.models import GlobalRole, RoleCode, VisibilityLevel
from apps.inspections.models import (
    ObservationSeverity,
    SyncEntityType,
    SyncOperationReceipt,
    Visit,
    VisitPublishedSnapshot,
    VisitStatus,
    VisitStatusTransition,
    VisitType,
)
from apps.inspections.services import (
    archive_visit,
    create_observation,
    create_visit,
    reopen_visit_for_correction,
    return_visit_to_progress,
    seed_artec_standard_template,
    start_visit,
    submit_visit_for_review,
    update_observation,
    update_visit_content,
    validate_and_publish_visit,
)
from apps.inspections.sync import (
    sync_create_observation,
    sync_create_visit,
    sync_update_observation,
    sync_visit_batch,
)
from apps.properties.models import Building, BuildingType, Equipment, EquipmentCategory, Property
from apps.timeline.models import ActivityLog, ImmutableActivityLogError
from apps.timeline.policies import (
    activity_queryset_for_user,
    get_authorized_activity_or_403,
    serialize_activity_for_user,
)


@pytest.fixture
def isolated_32d_env(db):
    """Environnement de test 100 % isolé pour le Cycle 3.2D (sans toucher au dossier pilote)."""
    roles = seed_default_roles()
    template_v1 = seed_artec_standard_template()

    steward_lead_a = User.objects.create_user(
        email="lead.a.32d@test.local",
        first_name="Lead",
        last_name="Alpha",
        global_role=GlobalRole.STEWARD,
    )
    steward_support_a = User.objects.create_user(
        email="support.a.32d@test.local",
        first_name="Support",
        last_name="Alpha",
        global_role=GlobalRole.STEWARD,
    )
    steward_lead_b = User.objects.create_user(
        email="lead.b.32d@test.local",
        first_name="Lead",
        last_name="Beta",
        global_role=GlobalRole.STEWARD,
    )
    owner_a = User.objects.create_user(
        email="owner.a.32d@test.local",
        first_name="Owner",
        last_name="Alpha",
        global_role=GlobalRole.OWNER,
    )
    occupant_a = User.objects.create_user(
        email="occupant.a.32d@test.local",
        first_name="Occupant",
        last_name="Alpha",
        global_role=GlobalRole.OWNER,
    )
    contractor_a = User.objects.create_user(
        email="contractor.a.32d@test.local",
        first_name="Contractor",
        last_name="Alpha",
        global_role=GlobalRole.CONTRACTOR,
    )

    prop_a = Property.objects.create(
        reference_code="P-TEST-32D-ALPHA",
        name="Chalet ActivityLog Alpha",
        address_line1="100 chemin Audit",
        municipality="Rawdon",
        access_instructions="CODE SECRET 4321",
    )
    prop_b = Property.objects.create(
        reference_code="P-TEST-32D-BETA",
        name="Chalet ActivityLog Beta",
        address_line1="200 chemin Audit",
        municipality="Sutton",
    )

    PropertyMembership.objects.create(
        user=steward_lead_a, property=prop_a, role=roles[RoleCode.STEWARD_LEAD]
    )
    PropertyMembership.objects.create(
        user=steward_support_a, property=prop_a, role=roles[RoleCode.STEWARD_SUPPORT]
    )
    PropertyMembership.objects.create(user=owner_a, property=prop_a, role=roles[RoleCode.OWNER])
    PropertyMembership.objects.create(
        user=occupant_a, property=prop_a, role=roles[RoleCode.OCCUPANT_READONLY]
    )
    PropertyMembership.objects.create(
        user=contractor_a, property=prop_a, role=roles[RoleCode.CONTRACTOR]
    )
    PropertyMembership.objects.create(
        user=steward_lead_b, property=prop_b, role=roles[RoleCode.STEWARD_LEAD]
    )

    building_a = Building.objects.create(
        property=prop_a, name="Maison Audit Alpha", building_type=BuildingType.MAIN_HOUSE
    )
    equipment_a = Equipment.objects.create(
        property=prop_a,
        building=building_a,
        category=EquipmentCategory.WATER_HEATER,
        name="Chauffe-eau Audit Alpha",
    )

    return {
        "template_v1": template_v1,
        "point_c01": template_v1.points.get(code="C01"),
        "point_c07": template_v1.points.get(code="C07"),
        "point_c15": template_v1.points.get(code="C15"),
        "steward_lead_a": steward_lead_a,
        "steward_support_a": steward_support_a,
        "steward_lead_b": steward_lead_b,
        "owner_a": owner_a,
        "occupant_a": occupant_a,
        "contractor_a": contractor_a,
        "prop_a": prop_a,
        "prop_b": prop_b,
        "equipment_a": equipment_a,
    }


@pytest.mark.django_db
def test_visit_lifecycle_records_activity_logs_and_enforces_visibility_by_role(isolated_32d_env):
    """
    Chaque étape clé du cycle de vie d'une visite journalise un événement ActivityLog.
    Le propriétaire et l'occupant ne voient que VISIT_VALIDATED et VISIT_ARCHIVED (après publication) ;
    le fournisseur et l'intendant d'une autre propriété ne voient rien.
    """
    env = isolated_32d_env
    prop_a = env["prop_a"]

    visit = create_visit(
        actor=env["steward_support_a"],
        prop=prop_a,
        visit_code="V-LOG-001",
        template=env["template_v1"],
        visit_type=VisitType.BSI,
    )
    visit = start_visit(actor=env["steward_support_a"], visit=visit)
    visit = update_visit_content(
        actor=env["steward_support_a"],
        visit=visit,
        expected_revision=visit.revision,
        owner_summary="Résumé initial.",
    )
    visit = submit_visit_for_review(actor=env["steward_support_a"], visit=visit)
    visit = return_visit_to_progress(
        actor=env["steward_lead_a"], visit=visit, reason="Complément toiture."
    )
    visit = submit_visit_for_review(actor=env["steward_support_a"], visit=visit)
    visit = validate_and_publish_visit(actor=env["steward_lead_a"], visit=visit)
    visit = reopen_visit_for_correction(
        actor=env["steward_lead_a"], visit=visit, reason="Précision hivernale."
    )
    visit = validate_and_publish_visit(
        actor=env["steward_lead_a"], visit=visit, reason="Revalidation v2."
    )
    visit = archive_visit(
        actor=env["steward_lead_a"], visit=visit, reason="Clôture annuelle."
    )

    steward_logs = list(
        activity_queryset_for_user(env["steward_lead_a"], prop_a).order_by("occurred_at", "created_at")
    )
    assert [entry.event_type for entry in steward_logs] == [
        "VISIT_CREATED",
        "VISIT_STARTED",
        "VISIT_UPDATED",
        "VISIT_SUBMITTED_FOR_REVIEW",
        "VISIT_RETURNED_TO_PROGRESS",
        "VISIT_SUBMITTED_FOR_REVIEW",
        "VISIT_VALIDATED",
        "VISIT_REOPENED_FOR_CORRECTION",
        "VISIT_VALIDATED",
        "VISIT_ARCHIVED",
    ]
    assert all(entry.target_model == "Visit" and entry.target_object_id == visit.id for entry in steward_logs)

    # Propriétaire et occupant : uniquement VISIT_VALIDATED (x2) et VISIT_ARCHIVED (publiée)
    owner_events = [
        entry.event_type
        for entry in activity_queryset_for_user(env["owner_a"], prop_a).order_by("occurred_at", "created_at")
    ]
    occupant_events = [
        entry.event_type
        for entry in activity_queryset_for_user(env["occupant_a"], prop_a).order_by("occurred_at", "created_at")
    ]
    assert owner_events == ["VISIT_VALIDATED", "VISIT_VALIDATED", "VISIT_ARCHIVED"]
    assert occupant_events == ["VISIT_VALIDATED", "VISIT_VALIDATED", "VISIT_ARCHIVED"]

    # Fournisseur et intendant d'une autre propriété : aucun événement de visite visible
    assert not activity_queryset_for_user(env["contractor_a"], prop_a).exists()
    assert not activity_queryset_for_user(env["steward_lead_b"], prop_a).exists()


@pytest.mark.django_db
def test_archiving_unpublished_visit_logs_internal_only_and_stays_invisible_to_owner(
    isolated_32d_env,
):
    """Archiver une visite jamais publiée journalise VISIT_ARCHIVED en INTERNAL_ONLY uniquement."""
    env = isolated_32d_env
    prop_a = env["prop_a"]

    visit = create_visit(
        actor=env["steward_lead_a"],
        prop=prop_a,
        visit_code="V-LOG-UNPUB",
        template=env["template_v1"],
    )
    archive_visit(actor=env["steward_lead_a"], visit=visit, reason="Visite annulée.")

    archived_log = ActivityLog.objects.filter(
        property=prop_a, target_object_id=visit.id, event_type="VISIT_ARCHIVED"
    ).first()
    assert archived_log is not None
    assert archived_log.visibility == VisibilityLevel.INTERNAL_ONLY
    assert not activity_queryset_for_user(env["owner_a"], prop_a).exists()
    assert not activity_queryset_for_user(env["occupant_a"], prop_a).exists()
    assert not activity_queryset_for_user(env["contractor_a"], prop_a).exists()


@pytest.mark.django_db
def test_visit_observations_log_internal_only_before_validation_and_standalone_respects_visibility(
    isolated_32d_env,
):
    """
    Les observations créées/modifiées sur une visite sont journalisées en INTERNAL_ONLY
    (aucune fuite pré-validation au propriétaire).
    Les observations ponctuelles hors visite respectent leur visibilité propre.
    """
    env = isolated_32d_env
    prop_a = env["prop_a"]

    visit = create_visit(
        actor=env["steward_lead_a"],
        prop=prop_a,
        visit_code="V-LOG-OBS",
        template=env["template_v1"],
    )
    visit = start_visit(actor=env["steward_lead_a"], visit=visit)
    obs = create_observation(
        actor=env["steward_lead_a"],
        prop=prop_a,
        visit=visit,
        inspection_point=env["point_c07"],
        severity=ObservationSeverity.DEFECT,
        note="Bardeau arraché côté Nord.",
        internal_note="SECRET OBS INTERNE 32D",
        visibility=VisibilityLevel.OWNER_VISIBLE,
    )
    obs = update_observation(
        actor=env["steward_lead_a"],
        observation=obs,
        expected_revision=obs.revision,
        note="Bardeau arraché confirmé.",
    )

    obs_logs = list(
        ActivityLog.objects.filter(property=prop_a, target_object_id=obs.id).order_by(
            "occurred_at", "created_at"
        )
    )
    assert [entry.event_type for entry in obs_logs] == ["OBSERVATION_RECORDED", "OBSERVATION_UPDATED"]
    assert all(entry.visibility == VisibilityLevel.INTERNAL_ONLY for entry in obs_logs)
    assert not activity_queryset_for_user(env["owner_a"], prop_a).exists()

    # Observation ponctuelle hors visite (OWNER_VISIBLE) -> visible au propriétaire
    standalone_shared = create_observation(
        actor=env["steward_lead_a"],
        prop=prop_a,
        equipment=env["equipment_a"],
        severity=ObservationSeverity.INDICE,
        note="Suintement léger sur le chauffe-eau.",
        internal_note="SECRET STANDALONE 32D",
        visibility=VisibilityLevel.OWNER_VISIBLE,
    )
    standalone_internal = create_observation(
        actor=env["steward_lead_a"],
        prop=prop_a,
        equipment=env["equipment_a"],
        severity=ObservationSeverity.INDICE,
        note="Vigilance interne uniquement.",
        visibility=VisibilityLevel.INTERNAL_ONLY,
    )

    owner_target_ids = set(
        activity_queryset_for_user(env["owner_a"], prop_a).values_list("target_object_id", flat=True)
    )
    assert standalone_shared.id in owner_target_ids
    assert standalone_internal.id not in owner_target_ids
    assert obs.id not in owner_target_ids


@pytest.mark.django_db
def test_mandatory_activity_log_failure_rolls_back_business_operation_atomically(isolated_32d_env):
    """
    Les événements obligatoires sont enregistrés dans la même transaction que l'opération métier :
    un échec d'enregistrement dans ActivityLog annule intégralement l'opération.
    """
    env = isolated_32d_env
    prop_a = env["prop_a"]

    # 1. Échec ActivityLog lors de create_visit -> aucune Visit créée
    with (
        patch("apps.timeline.services.ActivityLog.objects.create", side_effect=RuntimeError("Panne ActivityLog")),
        pytest.raises(RuntimeError, match="Panne ActivityLog"),
    ):
        create_visit(
            actor=env["steward_lead_a"],
            prop=prop_a,
            visit_code="V-ROLLBACK-LOG",
            template=env["template_v1"],
        )
    assert not Visit.objects.filter(property=prop_a, visit_code="V-ROLLBACK-LOG").exists()

    # Préparation nominale d'une visite en TO_REVIEW
    visit = create_visit(
        actor=env["steward_lead_a"],
        prop=prop_a,
        visit_code="V-ROLLBACK-VAL",
        template=env["template_v1"],
    )
    visit = start_visit(actor=env["steward_lead_a"], visit=visit)
    visit = submit_visit_for_review(actor=env["steward_lead_a"], visit=visit)
    rev_before = visit.revision
    transitions_before = VisitStatusTransition.objects.filter(visit=visit).count()

    # 2. Échec ActivityLog lors de validate_and_publish_visit -> rollback statut, snapshot et transition
    with (
        patch("apps.timeline.services.ActivityLog.objects.create", side_effect=RuntimeError("Panne ActivityLog val")),
        pytest.raises(RuntimeError, match="Panne ActivityLog val"),
    ):
        validate_and_publish_visit(actor=env["steward_lead_a"], visit=visit)

    visit.refresh_from_db()
    assert visit.status == VisitStatus.TO_REVIEW
    assert visit.published_to_owner_at is None
    assert visit.revision == rev_before
    assert not VisitPublishedSnapshot.objects.filter(visit=visit).exists()
    assert VisitStatusTransition.objects.filter(visit=visit).count() == transitions_before

    # 3. Échec ActivityLog lors de sync_create_visit -> ni Visit ni SyncOperationReceipt créés
    sync_id = uuid.uuid4()
    op_id = uuid.uuid4()
    with (
        patch("apps.timeline.services.ActivityLog.objects.create", side_effect=RuntimeError("Panne ActivityLog sync")),
        pytest.raises(RuntimeError, match="Panne ActivityLog sync"),
    ):
        sync_create_visit(
            actor=env["steward_lead_a"],
            prop=prop_a,
            visit_code="V-ROLLBACK-SYNC",
            template=env["template_v1"],
            client_sync_id=sync_id,
            operation_id=op_id,
        )
    assert not Visit.objects.filter(client_sync_id=sync_id).exists()
    assert not SyncOperationReceipt.objects.filter(operation_id=op_id).exists()


@pytest.mark.django_db
def test_offline_sync_logs_once_and_idempotent_replay_does_not_duplicate_activity_logs(
    isolated_32d_env,
):
    """
    La synchronisation hors-ligne journalise les opérations appliquées (avec source='offline_sync'),
    et les rejeux idempotents (IDEMPOTENT_REPLAY) ne créent aucun doublon dans ActivityLog.
    """
    env = isolated_32d_env
    prop_a = env["prop_a"]
    visit_sync_id = uuid.uuid4()
    visit_op_id = uuid.uuid4()
    obs_sync_id = uuid.uuid4()
    obs_op_id = uuid.uuid4()
    upd_op_id = uuid.uuid4()

    created_visit = sync_create_visit(
        actor=env["steward_lead_a"],
        prop=prop_a,
        visit_code="V-SYNC-LOG-01",
        template=env["template_v1"],
        client_sync_id=visit_sync_id,
        operation_id=visit_op_id,
    )
    created_obs = sync_create_observation(
        actor=env["steward_lead_a"],
        prop=prop_a,
        visit=created_visit.obj,
        inspection_point=env["point_c01"],
        severity=ObservationSeverity.RAS,
        note="Constat synchro initial.",
        client_sync_id=obs_sync_id,
        operation_id=obs_op_id,
    )
    sync_update_observation(
        actor=env["steward_lead_a"],
        observation=created_obs.obj,
        expected_revision=1,
        operation_id=upd_op_id,
        note="Constat synchro enrichi.",
    )

    logs_after_first = list(
        ActivityLog.objects.filter(property=prop_a).order_by("occurred_at", "created_at")
    )
    assert [entry.event_type for entry in logs_after_first] == [
        "VISIT_CREATED",
        "OBSERVATION_RECORDED",
        "OBSERVATION_UPDATED",
    ]
    assert all(entry.visibility == VisibilityLevel.INTERNAL_ONLY for entry in logs_after_first)
    assert logs_after_first[0].payload.get("source") == "offline_sync"
    assert logs_after_first[0].payload.get("operation_id") == str(visit_op_id)

    # Rejeu idempotent des 3 opérations -> zéro nouvel ActivityLog
    sync_create_visit(
        actor=env["steward_lead_a"],
        prop=prop_a,
        visit_code="V-SYNC-LOG-01",
        template=env["template_v1"],
        client_sync_id=visit_sync_id,
        operation_id=visit_op_id,
    )
    sync_create_observation(
        actor=env["steward_lead_a"],
        prop=prop_a,
        visit=created_visit.obj,
        inspection_point=env["point_c01"],
        severity=ObservationSeverity.RAS,
        note="Constat synchro initial.",
        client_sync_id=obs_sync_id,
        operation_id=obs_op_id,
    )
    sync_update_observation(
        actor=env["steward_lead_a"],
        observation=created_obs.obj,
        expected_revision=1,
        operation_id=upd_op_id,
        note="Constat synchro enrichi.",
    )

    assert ActivityLog.objects.filter(property=prop_a).count() == 3


@pytest.mark.django_db
def test_batch_sync_conflicts_log_internal_only_without_cross_property_or_private_leak(
    isolated_32d_env,
):
    """
    Les conflits rencontrés dans sync_visit_batch journalisent SYNC_CONFLICT_DETECTED
    en INTERNAL_ONLY sans jamais révéler d'information d'une autre propriété ni de note interne.
    """
    env = isolated_32d_env
    prop_a = env["prop_a"]
    prop_b = env["prop_b"]

    sync_id_a = uuid.uuid4()
    created_a = sync_create_visit(
        actor=env["steward_lead_a"],
        prop=prop_a,
        visit_code="V-CONFLICT-LOG-A",
        template=env["template_v1"],
        client_sync_id=sync_id_a,
    )

    # 1. Conflit REVISION_CONFLICT et CLOCK_SKEW dans un lot sur prop_a
    batch_a = sync_visit_batch(
        actor=env["steward_lead_a"],
        prop=prop_a,
        operations=[
            {
                "entity_type": SyncEntityType.VISIT,
                "action": "UPDATE",
                "operation_id": uuid.uuid4(),
                "visit": created_a.obj,
                "expected_revision": 99,
                "owner_summary": "Conflit révision",
            },
            {
                "entity_type": SyncEntityType.OBSERVATION,
                "action": "CREATE",
                "operation_id": uuid.uuid4(),
                "client_sync_id": uuid.uuid4(),
                "visit": created_a.obj,
                "inspection_point": env["point_c01"],
                "severity": ObservationSeverity.RAS,
                "client_captured_at": timezone.now() + timedelta(minutes=25),
            },
        ],
    )
    assert batch_a.has_conflicts is True

    conflict_logs_a = list(
        ActivityLog.objects.filter(property=prop_a, event_type="SYNC_CONFLICT_DETECTED").order_by(
            "occurred_at", "created_at"
        )
    )
    assert len(conflict_logs_a) == 2
    assert {c.payload.get("conflict_code") for c in conflict_logs_a} == {
        "REVISION_CONFLICT",
        "CLOCK_SKEW",
    }
    assert all(c.visibility == VisibilityLevel.INTERNAL_ONLY for c in conflict_logs_a)
    assert not activity_queryset_for_user(env["owner_a"], prop_a).exists()
    assert not activity_queryset_for_user(env["contractor_a"], prop_a).exists()

    # 2. Collision inter-propriété sur prop_b -> journalisée sur prop_b SANS fuite de prop_a
    batch_b = sync_visit_batch(
        actor=env["steward_lead_b"],
        prop=prop_b,
        operations=[
            {
                "entity_type": SyncEntityType.VISIT,
                "action": "CREATE",
                "operation_id": uuid.uuid4(),
                "client_sync_id": sync_id_a,
                "visit_code": "V-BETA-COLLISION",
                "template": env["template_v1"],
            }
        ],
    )
    assert batch_b.has_conflicts is True
    conflict_log_b = ActivityLog.objects.filter(
        property=prop_b, event_type="SYNC_CONFLICT_DETECTED"
    ).first()
    assert conflict_log_b is not None
    assert conflict_log_b.visibility == VisibilityLevel.INTERNAL_ONLY
    assert conflict_log_b.payload.get("conflict_code") == "CLIENT_SYNC_ID_COLLISION"
    assert str(created_a.obj.id) not in str(conflict_log_b.payload)
    assert "V-CONFLICT-LOG-A" not in str(conflict_log_b.payload)
    assert "V-CONFLICT-LOG-A" not in conflict_log_b.summary


@pytest.mark.django_db
def test_inspection_activity_logs_never_expose_internal_notes_or_access_instructions(
    isolated_32d_env,
):
    """Aucun ActivityLog (summary ou payload) ne doit jamais contenir de notes internes ou codes d'accès."""
    env = isolated_32d_env
    prop_a = env["prop_a"]

    visit = create_visit(
        actor=env["steward_lead_a"],
        prop=prop_a,
        visit_code="V-SECRET-32D",
        template=env["template_v1"],
    )
    visit = start_visit(actor=env["steward_lead_a"], visit=visit)
    visit = update_visit_content(
        actor=env["steward_lead_a"],
        visit=visit,
        expected_revision=visit.revision,
        owner_summary="Bilan rassurant.",
        internal_notes="CONFIDENTIEL VISITE 32D NE JAMAIS LOGUER",
    )
    create_observation(
        actor=env["steward_lead_a"],
        prop=prop_a,
        visit=visit,
        inspection_point=env["point_c01"],
        severity=ObservationSeverity.RAS,
        note="Façades conformes.",
        internal_note="CONFIDENTIEL OBS 32D NE JAMAIS LOGUER",
        visibility=VisibilityLevel.OWNER_VISIBLE,
    )
    create_observation(
        actor=env["steward_lead_a"],
        prop=prop_a,
        visit=visit,
        inspection_point=env["point_c15"],
        severity=ObservationSeverity.INDICE,
        note="CONSTAT INTERNE UNIQUEMENT 32D",
        internal_note="SECRET INTERNE OBS2 32D",
        visibility=VisibilityLevel.INTERNAL_ONLY,
    )
    visit = submit_visit_for_review(actor=env["steward_lead_a"], visit=visit)
    visit = validate_and_publish_visit(actor=env["steward_lead_a"], visit=visit)

    all_logs = list(ActivityLog.objects.filter(property=prop_a))
    assert len(all_logs) >= 6
    serialized_all = " ".join(f"{log.summary} {log.payload}" for log in all_logs)
    for secret in (
        "CONFIDENTIEL VISITE 32D",
        "CONFIDENTIEL OBS 32D",
        "CONSTAT INTERNE UNIQUEMENT 32D",
        "SECRET INTERNE OBS2 32D",
        "CODE SECRET 4321",
    ):
        assert secret not in serialized_all

    owner_logs = list(activity_queryset_for_user(env["owner_a"], prop_a))
    assert len(owner_logs) == 1
    assert owner_logs[0].event_type == "VISIT_VALIDATED"


@pytest.mark.django_db
def test_inspection_activity_logs_remain_append_only_in_django_and_postgres(isolated_32d_env):
    """Les ActivityLog générés par les inspections héritent du verrou append-only Django + PostgreSQL."""
    env = isolated_32d_env
    prop_a = env["prop_a"]

    visit = create_visit(
        actor=env["steward_lead_a"],
        prop=prop_a,
        visit_code="V-IMMUT-LOG",
        template=env["template_v1"],
    )
    visit = start_visit(actor=env["steward_lead_a"], visit=visit)
    visit = submit_visit_for_review(actor=env["steward_lead_a"], visit=visit)
    validate_and_publish_visit(actor=env["steward_lead_a"], visit=visit)

    validated_log = ActivityLog.objects.filter(
        property=prop_a, target_object_id=visit.id, event_type="VISIT_VALIDATED"
    ).first()
    assert validated_log is not None

    validated_log.summary = "Falsification"
    with pytest.raises(ImmutableActivityLogError):
        validated_log.save()
    with pytest.raises(ImmutableActivityLogError):
        validated_log.delete()
    with pytest.raises(ImmutableActivityLogError):
        ActivityLog.objects.filter(pk=validated_log.pk).update(summary="Bulk")

    with pytest.raises(DatabaseError), transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE timeline_activitylog SET summary = %s WHERE id = %s",
                ["Falsification SQL", str(validated_log.id)],
            )
    with pytest.raises(DatabaseError), transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(
                "DELETE FROM timeline_activitylog WHERE id = %s",
                [str(validated_log.id)],
            )


@pytest.mark.django_db
def test_direct_activity_uuid_access_and_allowlist_projection_enforce_rbac_anti_idor(
    isolated_32d_env,
):
    """
    Section 3 : get_authorized_activity_or_403 et serialize_activity_for_user bloquent
    les accès directs par UUID selon le rôle et la propriété (anti-IDOR individuel),
    et omettent payload pour CONTRACTOR.
    """
    env = isolated_32d_env
    prop_a = env["prop_a"]

    visit = create_visit(
        actor=env["steward_lead_a"],
        prop=prop_a,
        visit_code="V-IDOR-LOG",
        template=env["template_v1"],
    )
    visit = start_visit(actor=env["steward_lead_a"], visit=visit)
    visit = submit_visit_for_review(actor=env["steward_lead_a"], visit=visit)
    visit = validate_and_publish_visit(actor=env["steward_lead_a"], visit=visit)

    # Observation ponctuelle hors visite partagée au fournisseur
    contractor_obs = create_observation(
        actor=env["steward_lead_a"],
        prop=prop_a,
        equipment=env["equipment_a"],
        severity=ObservationSeverity.DEFECT,
        note="Fuite raccords chauffe-eau à réparer.",
        visibility=VisibilityLevel.CONTRACTOR_SHARED,
    )

    internal_log = ActivityLog.objects.get(
        property=prop_a, target_object_id=visit.id, event_type="VISIT_CREATED"
    )
    validated_log = ActivityLog.objects.get(
        property=prop_a, target_object_id=visit.id, event_type="VISIT_VALIDATED"
    )
    contractor_log = ActivityLog.objects.get(
        property=prop_a, target_object_id=contractor_obs.id, event_type="OBSERVATION_RECORDED"
    )

    # 1. Propriétaire et occupant : accès direct autorisé sur VISIT_VALIDATED, refusé (403) sur INTERNAL_ONLY
    for reader in (env["owner_a"], env["occupant_a"]):
        assert get_authorized_activity_or_403(reader, validated_log.id).id == validated_log.id
        serialized = serialize_activity_for_user(reader, validated_log)
        assert serialized["event_type"] == "VISIT_VALIDATED"
        assert serialized["payload"]["visit_code"] == "V-IDOR-LOG"
        with pytest.raises(PermissionDenied):
            get_authorized_activity_or_403(reader, internal_log.id)
        with pytest.raises(PermissionDenied):
            serialize_activity_for_user(reader, internal_log)

    # 2. Fournisseur : 403 sur VISIT_VALIDATED (même OWNER_VISIBLE !) et 403 sur INTERNAL_ONLY
    with pytest.raises(PermissionDenied):
        get_authorized_activity_or_403(env["contractor_a"], validated_log.id)
    with pytest.raises(PermissionDenied):
        serialize_activity_for_user(env["contractor_a"], validated_log)
    with pytest.raises(PermissionDenied):
        get_authorized_activity_or_403(env["contractor_a"], internal_log.id)

    # Sur CONTRACTOR_SHARED : accès autorisé mais clé payload physiquement omise (allow-list)
    contractor_view = serialize_activity_for_user(env["contractor_a"], contractor_log)
    assert contractor_view["event_type"] == "OBSERVATION_RECORDED"
    assert "payload" not in contractor_view

    # 3. Intendant d'une autre propriété (prop_b) : 403 sur tous les logs de prop_a
    for entry in (internal_log, validated_log, contractor_log):
        with pytest.raises(PermissionDenied):
            get_authorized_activity_or_403(env["steward_lead_b"], entry.id)
        with pytest.raises(PermissionDenied):
            serialize_activity_for_user(env["steward_lead_b"], entry)

    # 4. Compte désactivé : 403 même s'il était intendant de prop_a
    steward = env["steward_lead_a"]
    steward.is_active = False
    steward.save(update_fields=["is_active", "updated_at"])
    with pytest.raises(PermissionDenied):
        get_authorized_activity_or_403(steward, validated_log.id)


@pytest.mark.django_db
def test_batch_conflict_log_failure_preserves_rollback_and_interrupted_batch_logs_once(
    isolated_32d_env,
):
    """
    Section 1 & 4 :
    - Une erreur lors de la journalisation d'un conflit de lot ne transforme jamais
      l'opération en conflit en mutation partielle.
    - Un lot interrompu puis repris produit exactement 1 ActivityLog par opération appliquée.
    """
    env = isolated_32d_env
    prop_a = env["prop_a"]

    visit = create_visit(
        actor=env["steward_lead_a"],
        prop=prop_a,
        visit_code="V-LOG-SAFE-01",
        template=env["template_v1"],
    )
    visit = update_visit_content(
        actor=env["steward_lead_a"],
        visit=visit,
        expected_revision=1,
        owner_summary="Version serveur intacte.",
    )
    assert visit.revision == 2

    # 1. Conflit de révision + panne simulée lors de record_activity(SYNC_CONFLICT_DETECTED)
    with (
        patch("apps.inspections.sync.record_activity", side_effect=RuntimeError("Panne log conflit")),
        pytest.raises(RuntimeError, match="Panne log conflit"),
    ):
        sync_visit_batch(
            actor=env["steward_lead_a"],
            prop=prop_a,
            operations=[
                {
                    "entity_type": SyncEntityType.VISIT,
                    "action": "UPDATE",
                    "operation_id": uuid.uuid4(),
                    "visit": visit,
                    "expected_revision": 1,
                    "owner_summary": "NE DOIT JAMAIS ÊTRE PERSISTÉ",
                }
            ],
        )

    visit.refresh_from_db()
    assert visit.revision == 2
    assert visit.owner_summary == "Version serveur intacte."

    # 2. Lot interrompu puis repris : zéro doublon dans ActivityLog
    visit_sync_id = uuid.uuid4()
    batch_ops = [
        {
            "entity_type": SyncEntityType.VISIT,
            "action": "CREATE",
            "operation_id": uuid.uuid4(),
            "client_sync_id": visit_sync_id,
            "visit_code": "V-BATCH-LOG-02",
            "template": env["template_v1"],
        },
        {
            "entity_type": SyncEntityType.OBSERVATION,
            "action": "CREATE",
            "operation_id": uuid.uuid4(),
            "client_sync_id": uuid.uuid4(),
            "visit_client_sync_id": visit_sync_id,
            "inspection_point": env["point_c01"],
            "severity": ObservationSeverity.RAS,
        },
        {
            "entity_type": SyncEntityType.OBSERVATION,
            "action": "CREATE",
            "operation_id": uuid.uuid4(),
            "client_sync_id": uuid.uuid4(),
            "visit_client_sync_id": visit_sync_id,
            "inspection_point": env["point_c07"],
            "severity": ObservationSeverity.INDICE,
        },
    ]

    logs_before_batch = ActivityLog.objects.filter(property=prop_a).count()
    counter = {"obs": 0}
    real_create_obs = sync_create_observation

    def drop_on_second_obs(*args, **kwargs):
        counter["obs"] += 1
        if counter["obs"] == 2:
            raise ConnectionError("Coupure réseau")
        return real_create_obs(*args, **kwargs)

    with (
        patch("apps.inspections.sync.sync_create_observation", side_effect=drop_on_second_obs),
        pytest.raises(ConnectionError, match="Coupure réseau"),
    ):
        sync_visit_batch(actor=env["steward_lead_a"], prop=prop_a, operations=batch_ops)

    # Après reprise complète : exactement +3 ActivityLog (1 VISIT_CREATED + 2 OBSERVATION_RECORDED)
    sync_visit_batch(actor=env["steward_lead_a"], prop=prop_a, operations=batch_ops)
    assert ActivityLog.objects.filter(property=prop_a).count() == logs_before_batch + 3

