"""Tests TDD comportementaux — Sous-cycle 3.2C : Synchronisation, idempotence et conflits (données isolées)."""

import uuid
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DatabaseError, IntegrityError, connection, transaction
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.accounts.models import PropertyMembership, User
from apps.accounts.services import seed_default_roles
from apps.core.models import GlobalRole, RoleCode
from apps.inspections.models import (
    ImmutableInspectionAuditError,
    Observation,
    ObservationSeverity,
    SyncOperationReceipt,
    Visit,
    VisitType,
)
from apps.inspections.services import (
    create_observation,
    create_visit,
    seed_artec_standard_template,
    start_visit,
    submit_visit_for_review,
    update_observation,
    update_visit_content,
    validate_and_publish_visit,
)
from apps.inspections.sync import (
    SyncConflictError,
    SyncEntityType,
    SyncOutcome,
    compute_canonical_payload_sha256,
    sync_create_observation,
    sync_create_visit,
    sync_update_observation,
    sync_update_visit,
    sync_visit_batch,
)
from apps.properties.models import Property


@pytest.fixture
def isolated_32c_env(db):
    """Environnement de test 100 % isolé pour le Cycle 3.2C (sans toucher au dossier pilote)."""
    roles = seed_default_roles()
    template_v1 = seed_artec_standard_template()

    steward_a1 = User.objects.create_user(
        email="steward.a1.32c@test.local",
        first_name="Steward",
        last_name="Un",
        global_role=GlobalRole.STEWARD,
    )
    steward_a2 = User.objects.create_user(
        email="steward.a2.32c@test.local",
        first_name="Steward",
        last_name="Deux",
        global_role=GlobalRole.STEWARD,
    )
    steward_b = User.objects.create_user(
        email="steward.b.32c@test.local",
        first_name="Steward",
        last_name="Beta",
        global_role=GlobalRole.STEWARD,
    )
    owner_a = User.objects.create_user(
        email="owner.a.32c@test.local",
        first_name="Owner",
        last_name="Alpha",
        global_role=GlobalRole.OWNER,
    )
    occupant_a = User.objects.create_user(
        email="occupant.a.32c@test.local",
        first_name="Occupant",
        last_name="Alpha",
        global_role=GlobalRole.OWNER,
    )
    contractor_a = User.objects.create_user(
        email="contractor.a.32c@test.local",
        first_name="Contractor",
        last_name="Alpha",
        global_role=GlobalRole.CONTRACTOR,
    )

    prop_a = Property.objects.create(
        reference_code="P-TEST-32C-ALPHA",
        name="Chalet Sync Alpha",
        address_line1="100 chemin Sync",
        municipality="Rawdon",
        active_feature_codes=["D07"],
    )
    prop_b = Property.objects.create(
        reference_code="P-TEST-32C-BETA",
        name="Chalet Sync Beta",
        address_line1="200 chemin Sync",
        municipality="Sutton",
    )

    PropertyMembership.objects.create(
        user=steward_a1, property=prop_a, role=roles[RoleCode.STEWARD_LEAD]
    )
    PropertyMembership.objects.create(
        user=steward_a2, property=prop_a, role=roles[RoleCode.STEWARD_SUPPORT]
    )
    PropertyMembership.objects.create(user=owner_a, property=prop_a, role=roles[RoleCode.OWNER])
    PropertyMembership.objects.create(
        user=occupant_a, property=prop_a, role=roles[RoleCode.OCCUPANT_READONLY]
    )
    PropertyMembership.objects.create(
        user=contractor_a, property=prop_a, role=roles[RoleCode.CONTRACTOR]
    )
    PropertyMembership.objects.create(
        user=steward_b, property=prop_b, role=roles[RoleCode.STEWARD_LEAD]
    )

    return {
        "template_v1": template_v1,
        "point_c01": template_v1.points.get(code="C01"),
        "point_c07": template_v1.points.get(code="C07"),
        "point_c15": template_v1.points.get(code="C15"),
        "steward_a1": steward_a1,
        "steward_a2": steward_a2,
        "steward_b": steward_b,
        "owner_a": owner_a,
        "occupant_a": occupant_a,
        "contractor_a": contractor_a,
        "prop_a": prop_a,
        "prop_b": prop_b,
    }


@pytest.mark.django_db
def test_create_visit_and_observation_with_client_sync_id_is_idempotent_on_replay(
    isolated_32c_env,
):
    """
    La réémission identique d'une création (Visit ou Observation) avec le même client_sync_id
    est idempotente : aucun doublon, révision inchangée, statut IDEMPOTENT_REPLAY.
    """
    env = isolated_32c_env
    visit_sync_id = uuid.uuid4()
    visit_op_id = uuid.uuid4()
    captured_at = timezone.now() - timedelta(minutes=10)

    first_visit = sync_create_visit(
        actor=env["steward_a1"],
        prop=env["prop_a"],
        visit_code="V-SYNC-001",
        template=env["template_v1"],
        visit_type=VisitType.BSI,
        weather_conditions="Ensoleillé, 4°C",
        client_sync_id=visit_sync_id,
        operation_id=visit_op_id,
        client_captured_at=captured_at,
    )
    assert first_visit.status == SyncOutcome.CREATED
    assert first_visit.revision == 1
    assert first_visit.entity_id is not None
    assert first_visit.server_synced_at is not None

    # Réémission identique (ex. réponse perdue en zone blanche)
    replay_visit = sync_create_visit(
        actor=env["steward_a1"],
        prop=env["prop_a"],
        visit_code="V-SYNC-001",
        template=env["template_v1"],
        visit_type=VisitType.BSI,
        weather_conditions="Ensoleillé, 4°C",
        client_sync_id=visit_sync_id,
        operation_id=visit_op_id,
        client_captured_at=captured_at,
    )
    assert replay_visit.status == SyncOutcome.IDEMPOTENT_REPLAY
    assert replay_visit.entity_id == first_visit.entity_id
    assert replay_visit.revision == 1
    assert Visit.objects.filter(property=env["prop_a"]).count() == 1

    # Même garantie d'idempotence sur Observation
    obs_sync_id = uuid.uuid4()
    obs_op_id = uuid.uuid4()
    first_obs = sync_create_observation(
        actor=env["steward_a1"],
        prop=env["prop_a"],
        visit=first_visit.obj,
        inspection_point=env["point_c01"],
        severity=ObservationSeverity.RAS,
        note="Façades conformes lors du relevé terrain.",
        client_sync_id=obs_sync_id,
        operation_id=obs_op_id,
        client_captured_at=captured_at,
    )
    assert first_obs.status == SyncOutcome.CREATED
    assert first_obs.revision == 1

    replay_obs = sync_create_observation(
        actor=env["steward_a1"],
        prop=env["prop_a"],
        visit=first_visit.obj,
        inspection_point=env["point_c01"],
        severity=ObservationSeverity.RAS,
        note="Façades conformes lors du relevé terrain.",
        client_sync_id=obs_sync_id,
        operation_id=obs_op_id,
        client_captured_at=captured_at,
    )
    assert replay_obs.status == SyncOutcome.IDEMPOTENT_REPLAY
    assert replay_obs.entity_id == first_obs.entity_id
    assert replay_obs.revision == 1
    assert Observation.objects.filter(visit=first_visit.obj).count() == 1


@pytest.mark.django_db
def test_reusing_client_sync_id_with_divergent_payload_or_other_property_is_rejected(
    isolated_32c_env,
):
    """
    Réutiliser un client_sync_id existant avec des données différentes ou sur une autre propriété
    ne doit jamais écraser silencieusement ni exposer les données d'une autre propriété.
    """
    env = isolated_32c_env
    visit_sync_id = uuid.uuid4()
    created = sync_create_visit(
        actor=env["steward_a1"],
        prop=env["prop_a"],
        visit_code="V-SYNC-DIV-01",
        template=env["template_v1"],
        weather_conditions="Sec et clair",
        client_sync_id=visit_sync_id,
    )
    assert created.status == SyncOutcome.CREATED

    # 1. Même client_sync_id sur la même propriété mais payload divergent -> CLIENT_SYNC_ID_COLLISION
    with pytest.raises(SyncConflictError) as exc_info:
        sync_create_visit(
            actor=env["steward_a1"],
            prop=env["prop_a"],
            visit_code="V-SYNC-DIV-01",
            template=env["template_v1"],
            weather_conditions="Pluie battante (altération divergente)",
            client_sync_id=visit_sync_id,
        )
    assert exc_info.value.conflict_code == "CLIENT_SYNC_ID_COLLISION"
    created.obj.refresh_from_db()
    assert created.obj.weather_conditions == "Sec et clair"

    # 2. Même client_sync_id soumis sur une autre propriété (prop_b) par steward_b -> rejet sans aucune fuite
    with pytest.raises(SyncConflictError) as cross_exc:
        sync_create_visit(
            actor=env["steward_b"],
            prop=env["prop_b"],
            visit_code="V-SYNC-BETA-01",
            template=env["template_v1"],
            weather_conditions="Sec et clair",
            client_sync_id=visit_sync_id,
        )
    assert cross_exc.value.conflict_code == "CLIENT_SYNC_ID_COLLISION"
    assert cross_exc.value.entity_id is None
    assert cross_exc.value.current_revision is None
    assert cross_exc.value.server_state == {}
    assert str(created.entity_id) not in str(cross_exc.value)
    assert "V-SYNC-DIV-01" not in str(cross_exc.value)
    assert not Visit.objects.filter(property=env["prop_b"]).exists()


@pytest.mark.django_db
def test_optimistic_revision_conflict_detection_prevents_silent_overwrite_on_visit_and_observation(
    isolated_32c_env,
):
    """
    Deux soumissions concurrentes basées sur la même révision (rev 1) :
    - La première réussit et passe en rev 2.
    - La seconde est rejetée avec SyncConflictError (REVISION_CONFLICT) sans aucun écrasement silencieux.
    """
    env = isolated_32c_env
    visit = create_visit(
        actor=env["steward_a1"],
        prop=env["prop_a"],
        visit_code="V-CONC-001",
        template=env["template_v1"],
    )
    obs = create_observation(
        actor=env["steward_a1"],
        prop=env["prop_a"],
        visit=visit,
        inspection_point=env["point_c07"],
        severity=ObservationSeverity.INDICE,
        note="Note initiale rev 1.",
    )
    assert visit.revision == 1
    assert obs.revision == 1

    # --- Conflit de révision sur Visit ---
    res_visit_a = sync_update_visit(
        actor=env["steward_a1"],
        visit=visit,
        expected_revision=1,
        operation_id=uuid.uuid4(),
        owner_summary="Version Appareil 1",
    )
    assert res_visit_a.status == SyncOutcome.UPDATED
    assert res_visit_a.revision == 2

    with pytest.raises(SyncConflictError) as visit_exc:
        sync_update_visit(
            actor=env["steward_a2"],
            visit=visit,
            expected_revision=1,
            operation_id=uuid.uuid4(),
            owner_summary="Version Appareil 2 (obsolète)",
        )
    assert visit_exc.value.conflict_code == "REVISION_CONFLICT"
    assert visit_exc.value.expected_revision == 1
    assert visit_exc.value.current_revision == 2

    visit.refresh_from_db()
    assert visit.revision == 2
    assert visit.owner_summary == "Version Appareil 1"

    # --- Conflit de révision sur Observation ---
    res_obs_a = sync_update_observation(
        actor=env["steward_a1"],
        observation=obs,
        expected_revision=1,
        operation_id=uuid.uuid4(),
        note="Modification Appareil 1",
    )
    assert res_obs_a.status == SyncOutcome.UPDATED
    assert res_obs_a.revision == 2

    with pytest.raises(SyncConflictError) as obs_exc:
        sync_update_observation(
            actor=env["steward_a2"],
            observation=obs,
            expected_revision=1,
            operation_id=uuid.uuid4(),
            note="Modification Appareil 2 (obsolète)",
        )
    assert obs_exc.value.conflict_code == "REVISION_CONFLICT"
    assert obs_exc.value.expected_revision == 1
    assert obs_exc.value.current_revision == 2

    obs.refresh_from_db()
    assert obs.revision == 2
    assert obs.note == "Modification Appareil 1"


@pytest.mark.django_db
def test_replaying_same_update_operation_id_after_network_drop_is_idempotent_not_false_conflict(
    isolated_32c_env,
):
    """
    Si un UPDATE réussit côté serveur (rev 1 -> rev 2) mais que le réseau coupe avant l'accusé,
    réémettre exactement le même operation_id avec expected_revision=1 retourne IDEMPOTENT_REPLAY
    (et non un faux conflit de révision). Un payload altéré sur le même operation_id est rejeté.
    """
    env = isolated_32c_env
    visit = create_visit(
        actor=env["steward_a1"],
        prop=env["prop_a"],
        visit_code="V-RETRY-UPD",
        template=env["template_v1"],
    )
    obs = create_observation(
        actor=env["steward_a1"],
        prop=env["prop_a"],
        visit=visit,
        inspection_point=env["point_c15"],
        severity=ObservationSeverity.RAS,
        note="Initial.",
    )
    op_id = uuid.uuid4()

    first = sync_update_observation(
        actor=env["steward_a1"],
        observation=obs,
        expected_revision=1,
        operation_id=op_id,
        severity=ObservationSeverity.INDICE,
        note="Trace d'humidité détectée sous le ballon.",
    )
    assert first.status == SyncOutcome.UPDATED
    assert first.revision == 2

    # Réémission exacte après coupure réseau : reconnu comme IDEMPOTENT_REPLAY
    replay = sync_update_observation(
        actor=env["steward_a1"],
        observation=obs,
        expected_revision=1,
        operation_id=op_id,
        severity=ObservationSeverity.INDICE,
        note="Trace d'humidité détectée sous le ballon.",
    )
    assert replay.status == SyncOutcome.IDEMPOTENT_REPLAY
    assert replay.revision == 2

    # Même operation_id mais contenu différent -> OPERATION_ID_REUSED
    with pytest.raises(SyncConflictError) as exc_info:
        sync_update_observation(
            actor=env["steward_a1"],
            observation=obs,
            expected_revision=1,
            operation_id=op_id,
            severity=ObservationSeverity.DEFECT,
            note="Contenu altéré frauduleusement.",
        )
    assert exc_info.value.conflict_code == "OPERATION_ID_REUSED"
    obs.refresh_from_db()
    assert obs.revision == 2
    assert obs.note == "Trace d'humidité détectée sous le ballon."


@pytest.mark.django_db
def test_concurrent_grid_point_creation_with_distinct_sync_ids_raises_conflict_not_overwrite(
    isolated_32c_env,
):
    """
    Deux appareils hors-ligne créant la même ligne de grille (visit, point) avec des client_sync_id
    distincts : la seconde soumission déclenche SyncConflictError (GRID_POINT_CONFLICT) sans écraser.
    """
    env = isolated_32c_env
    visit = create_visit(
        actor=env["steward_a1"],
        prop=env["prop_a"],
        visit_code="V-GRID-CONC",
        template=env["template_v1"],
    )

    first = sync_create_observation(
        actor=env["steward_a1"],
        prop=env["prop_a"],
        visit=visit,
        inspection_point=env["point_c07"],
        severity=ObservationSeverity.INDICE,
        note="Constat Appareil 1 sur C07.",
        client_sync_id=uuid.uuid4(),
    )
    assert first.status == SyncOutcome.CREATED

    with pytest.raises(SyncConflictError) as exc_info:
        sync_create_observation(
            actor=env["steward_a2"],
            prop=env["prop_a"],
            visit=visit,
            inspection_point=env["point_c07"],
            severity=ObservationSeverity.DEFECT,
            note="Constat concurrent Appareil 2 sur C07.",
            client_sync_id=uuid.uuid4(),
        )
    assert exc_info.value.conflict_code == "GRID_POINT_CONFLICT"
    assert exc_info.value.entity_id == first.entity_id
    assert Observation.objects.filter(visit=visit, inspection_point=env["point_c07"]).count() == 1
    first.obj.refresh_from_db()
    assert first.obj.note == "Constat Appareil 1 sur C07."


@pytest.mark.django_db
def test_delayed_offline_sync_against_validated_visit_raises_locked_conflict(isolated_32c_env):
    """
    Une soumission hors-ligne tardive visant une visite déjà validée et partagée côté serveur
    lève SyncConflictError (LOCKED_VISIT_CONFLICT) sans altérer la visite ni son snapshot.
    """
    env = isolated_32c_env
    visit = create_visit(
        actor=env["steward_a1"],
        prop=env["prop_a"],
        visit_code="V-LOCK-SYNC",
        template=env["template_v1"],
    )
    visit = start_visit(actor=env["steward_a1"], visit=visit)
    visit = submit_visit_for_review(actor=env["steward_a1"], visit=visit)
    visit = validate_and_publish_visit(actor=env["steward_a1"], visit=visit)

    with pytest.raises(SyncConflictError) as visit_exc:
        sync_update_visit(
            actor=env["steward_a2"],
            visit=visit,
            expected_revision=visit.revision,
            operation_id=uuid.uuid4(),
            owner_summary="Synchro tardive hors-ligne",
        )
    assert visit_exc.value.conflict_code == "LOCKED_VISIT_CONFLICT"

    with pytest.raises(SyncConflictError) as obs_exc:
        sync_create_observation(
            actor=env["steward_a2"],
            prop=env["prop_a"],
            visit=visit,
            inspection_point=env["point_c01"],
            severity=ObservationSeverity.RAS,
            note="Observation tardive hors-ligne",
            client_sync_id=uuid.uuid4(),
        )
    assert obs_exc.value.conflict_code == "LOCKED_VISIT_CONFLICT"
    assert Observation.objects.filter(visit=visit).count() == 0


@pytest.mark.django_db
def test_interrupted_batch_sync_resumes_cleanly_without_duplicates_and_reports_item_conflicts(
    isolated_32c_env,
):
    """
    Synchronisation par lot interrompue en cours de route puis reprise :
    - Les items déjà appliqués avant la coupure répondent IDEMPOTENT_REPLAY à la reprise.
    - Les items restants sont créés sans doublon (avec résolution par visit_client_sync_id).
    - Un lot contenant un conflit de révision isole le conflit sans écraser silencieusement.
    """
    env = isolated_32c_env
    visit_sync_id = uuid.uuid4()
    obs_c01_sync_id = uuid.uuid4()
    obs_c07_sync_id = uuid.uuid4()
    obs_c15_sync_id = uuid.uuid4()
    captured_at = timezone.now() - timedelta(hours=1)

    batch_ops = [
        {
            "entity_type": SyncEntityType.VISIT,
            "action": "CREATE",
            "operation_id": uuid.uuid4(),
            "client_sync_id": visit_sync_id,
            "visit_code": "V-BATCH-001",
            "template": env["template_v1"],
            "visit_type": VisitType.BSI,
            "client_captured_at": captured_at,
        },
        {
            "entity_type": SyncEntityType.OBSERVATION,
            "action": "CREATE",
            "operation_id": uuid.uuid4(),
            "client_sync_id": obs_c01_sync_id,
            "visit_client_sync_id": visit_sync_id,
            "inspection_point": env["point_c01"],
            "severity": ObservationSeverity.RAS,
            "note": "Batch C01",
            "client_captured_at": captured_at,
        },
        {
            "entity_type": SyncEntityType.OBSERVATION,
            "action": "CREATE",
            "operation_id": uuid.uuid4(),
            "client_sync_id": obs_c07_sync_id,
            "visit_client_sync_id": visit_sync_id,
            "inspection_point": env["point_c07"],
            "severity": ObservationSeverity.INDICE,
            "note": "Batch C07",
            "client_captured_at": captured_at,
        },
        {
            "entity_type": SyncEntityType.OBSERVATION,
            "action": "CREATE",
            "operation_id": uuid.uuid4(),
            "client_sync_id": obs_c15_sync_id,
            "visit_client_sync_id": visit_sync_id,
            "inspection_point": env["point_c15"],
            "severity": ObservationSeverity.NOT_INSPECTED,
            "note": "Batch C15 non accessible",
            "client_captured_at": captured_at,
        },
    ]

    # 1. Interruption simulée à la 2e observation (après création réussie de Visit + C01)
    call_counter = {"obs": 0}
    real_sync_create_obs = sync_create_observation

    def fail_on_second_obs(*args, **kwargs):
        call_counter["obs"] += 1
        if call_counter["obs"] == 2:
            raise ConnectionError("Coupure réseau simulée au milieu du lot")
        return real_sync_create_obs(*args, **kwargs)

    with (
        patch("apps.inspections.sync.sync_create_observation", side_effect=fail_on_second_obs),
        pytest.raises(ConnectionError, match="Coupure réseau"),
    ):
        sync_visit_batch(actor=env["steward_a1"], prop=env["prop_a"], operations=batch_ops)

    assert Visit.objects.filter(client_sync_id=visit_sync_id).count() == 1
    assert Observation.objects.filter(visit__client_sync_id=visit_sync_id).count() == 1

    # 2. Reprise du lot complet : items 1-2 rejoués en IDEMPOTENT_REPLAY, items 3-4 créés
    resumed = sync_visit_batch(actor=env["steward_a1"], prop=env["prop_a"], operations=batch_ops)
    assert not resumed.has_conflicts
    assert [r.status for r in resumed.results] == [
        SyncOutcome.IDEMPOTENT_REPLAY,
        SyncOutcome.IDEMPOTENT_REPLAY,
        SyncOutcome.CREATED,
        SyncOutcome.CREATED,
    ]
    assert Visit.objects.filter(client_sync_id=visit_sync_id).count() == 1
    assert Observation.objects.filter(visit__client_sync_id=visit_sync_id).count() == 3

    # 3. Lot mixte contenant 1 mise à jour valide + 1 conflit de révision
    obs_c01 = Observation.objects.get(client_sync_id=obs_c01_sync_id)
    obs_c07 = Observation.objects.get(client_sync_id=obs_c07_sync_id)
    mixed = sync_visit_batch(
        actor=env["steward_a1"],
        prop=env["prop_a"],
        operations=[
            {
                "entity_type": SyncEntityType.OBSERVATION,
                "action": "UPDATE",
                "operation_id": uuid.uuid4(),
                "observation": obs_c07,
                "expected_revision": 1,
                "note": "Batch C07 mis à jour",
            },
            {
                "entity_type": SyncEntityType.OBSERVATION,
                "action": "UPDATE",
                "operation_id": uuid.uuid4(),
                "observation": obs_c01,
                "expected_revision": 99,
                "note": "Ne doit jamais écraser C01",
            },
        ],
    )
    assert mixed.has_conflicts is True
    assert mixed.results[0].status == SyncOutcome.UPDATED
    assert mixed.results[0].revision == 2
    assert mixed.results[1].status == SyncOutcome.CONFLICT
    assert mixed.results[1].conflict_code == "REVISION_CONFLICT"
    obs_c01.refresh_from_db()
    assert obs_c01.note == "Batch C01"


@pytest.mark.django_db
def test_client_and_server_timestamps_coherence_and_clock_skew_validation(isolated_32c_env):
    """
    Cohérence des horodatages :
    - Une capture hors-ligne dans le passé (timezone-aware) préserve sa date métier observed_at,
      tandis que server_synced_at est exclusivement généré par le serveur et clock_skew_seconds mesuré.
    - Un horodatage naïf ou dans le futur au-delà de MAX_CLIENT_CLOCK_SKEW est rejeté.
    """
    env = isolated_32c_env
    visit = create_visit(
        actor=env["steward_a1"],
        prop=env["prop_a"],
        visit_code="V-TIME-001",
        template=env["template_v1"],
    )

    # 1. Capture hors-ligne antérieure de 4 heures -> acceptée avec server_synced_at serveur
    before_sync = timezone.now()
    offline_captured_at = before_sync - timedelta(hours=4)
    res = sync_create_observation(
        actor=env["steward_a1"],
        prop=env["prop_a"],
        visit=visit,
        inspection_point=env["point_c01"],
        severity=ObservationSeverity.RAS,
        note="Relevé effectué 4h plus tôt hors-ligne.",
        client_sync_id=uuid.uuid4(),
        client_captured_at=offline_captured_at,
    )
    assert res.status == SyncOutcome.CREATED
    assert res.obj.observed_at == offline_captured_at
    assert res.client_captured_at == offline_captured_at
    assert res.server_synced_at is not None
    assert res.server_synced_at >= before_sync
    assert res.clock_skew_seconds is not None
    assert res.clock_skew_seconds >= 4 * 3600 - 5

    # 2. Horodatage naïf (sans fuseau horaire) -> conflit CLOCK_SKEW récupérable
    naive_dt = datetime(2026, 12, 2, 10, 0, 0)
    with pytest.raises(SyncConflictError) as naive_exc:
        sync_create_observation(
            actor=env["steward_a1"],
            prop=env["prop_a"],
            visit=visit,
            inspection_point=env["point_c07"],
            severity=ObservationSeverity.RAS,
            client_sync_id=uuid.uuid4(),
            client_captured_at=naive_dt,
        )
    assert naive_exc.value.conflict_code == "CLOCK_SKEW"
    assert naive_exc.value.server_state["retryable_after_correction"] is True

    # 3. Horodatage client dans le futur (+30 min > tolérance 5 min) -> CLOCK_SKEW récupérable
    future_dt = timezone.now() + timedelta(minutes=30)
    retry_sync_id = uuid.uuid4()
    with pytest.raises(SyncConflictError) as future_exc:
        sync_create_observation(
            actor=env["steward_a1"],
            prop=env["prop_a"],
            visit=visit,
            inspection_point=env["point_c15"],
            severity=ObservationSeverity.RAS,
            note="Capture avec horloge décalée",
            client_sync_id=retry_sync_id,
            client_captured_at=future_dt,
        )
    assert future_exc.value.conflict_code == "CLOCK_SKEW"
    assert future_exc.value.server_state["retryable_after_correction"] is True
    assert not Observation.objects.filter(visit=visit, inspection_point=env["point_c15"]).exists()

    # Nouvelle soumission après correction d'horloge -> aucune perte de capture terrain
    corrected_dt = timezone.now() - timedelta(days=14)
    recovered = sync_create_observation(
        actor=env["steward_a1"],
        prop=env["prop_a"],
        visit=visit,
        inspection_point=env["point_c15"],
        severity=ObservationSeverity.RAS,
        note="Capture avec horloge décalée",
        client_sync_id=retry_sync_id,
        client_captured_at=corrected_dt,
    )
    assert recovered.status == SyncOutcome.CREATED
    assert recovered.obj.observed_at == corrected_dt


@pytest.mark.django_db
def test_sync_rbac_anti_idor_and_extensible_envelope_for_future_media(isolated_32c_env):
    """
    Contrôle RBAC serveur sur toute opération de synchronisation (y compris tentative de replay
    inter-rôle / inter-propriété) + vérification du contrat d'empreinte canonique extensible médias.
    """
    env = isolated_32c_env
    visit_sync_id = uuid.uuid4()
    created = sync_create_visit(
        actor=env["steward_a1"],
        prop=env["prop_a"],
        visit_code="V-RBAC-SYNC",
        template=env["template_v1"],
        client_sync_id=visit_sync_id,
    )
    assert created.status == SyncOutcome.CREATED

    # OWNER, OCCUPANT, CONTRACTOR et intendant de prop_b ne peuvent rien synchroniser sur prop_a
    for forbidden in (env["owner_a"], env["occupant_a"], env["contractor_a"], env["steward_b"]):
        with pytest.raises(PermissionDenied):
            sync_create_visit(
                actor=forbidden,
                prop=env["prop_a"],
                visit_code="V-RBAC-SYNC",
                template=env["template_v1"],
                client_sync_id=visit_sync_id,
            )
        with pytest.raises(PermissionDenied):
            sync_update_visit(
                actor=forbidden,
                visit=created.obj,
                expected_revision=1,
                owner_summary="Tentative non autorisée",
            )

    # Contrat d'empreinte déterministe et types d'entités prêts pour photo / audio / vidéo / texte
    assert {
        SyncEntityType.VISIT,
        SyncEntityType.OBSERVATION,
        SyncEntityType.MEDIA_PHOTO,
        SyncEntityType.MEDIA_AUDIO,
        SyncEntityType.MEDIA_VIDEO,
    }.issubset(set(SyncEntityType))
    hash_1 = compute_canonical_payload_sha256({"b": 2, "a": "texte"})
    hash_2 = compute_canonical_payload_sha256({"a": "texte", "b": 2})
    hash_3 = compute_canonical_payload_sha256({"a": "autre", "b": 2})
    assert len(hash_1) == 64
    assert hash_1 == hash_2
    assert hash_1 != hash_3


@pytest.mark.django_db
def test_replay_returns_initial_resulting_revision_even_after_entity_progressed(isolated_32c_env):
    """
    Décision 1 : le rejeu d'une opération déjà appliquée (op_1 : rev 1 -> 2) doit retourner
    sa révision résultante initiale (2), même si l'entité a depuis progressé vers rev 3.
    De plus, l'arbitrage des conflits dépend de revision et jamais de l'horloge client.
    """
    env = isolated_32c_env
    visit = create_visit(
        actor=env["steward_a1"],
        prop=env["prop_a"],
        visit_code="V-PROG-REV",
        template=env["template_v1"],
    )
    obs = create_observation(
        actor=env["steward_a1"],
        prop=env["prop_a"],
        visit=visit,
        inspection_point=env["point_c01"],
        severity=ObservationSeverity.RAS,
        note="Rev 1",
    )
    op_1 = uuid.uuid4()
    op_2 = uuid.uuid4()
    t_recent = timezone.now() - timedelta(minutes=10)
    t_older = timezone.now() - timedelta(hours=3)

    r1 = sync_update_observation(
        actor=env["steward_a1"],
        observation=obs,
        expected_revision=1,
        operation_id=op_1,
        client_captured_at=t_recent,
        note="Rev 2",
    )
    assert r1.status == SyncOutcome.UPDATED
    assert r1.revision == 2

    # Une mise à jour avec horodatage client plus ancien mais expected_revision=2 valide est acceptée
    r2 = sync_update_observation(
        actor=env["steward_a1"],
        observation=obs,
        expected_revision=2,
        operation_id=op_2,
        client_captured_at=t_older,
        note="Rev 3",
    )
    assert r2.status == SyncOutcome.UPDATED
    assert r2.revision == 3

    # Rejeu tardif de op_1 : retourne la révision résultante initiale (2), sans modifier rev 3 en base
    replay_r1 = sync_update_observation(
        actor=env["steward_a1"],
        observation=obs,
        expected_revision=1,
        operation_id=op_1,
        client_captured_at=t_recent,
        note="Rev 2",
    )
    assert replay_r1.status == SyncOutcome.IDEMPOTENT_REPLAY
    assert replay_r1.revision == 2
    assert replay_r1.server_synced_at == r1.server_synced_at

    obs.refresh_from_db()
    assert obs.revision == 3
    assert obs.note == "Rev 3"

    # Rejeu d'op_1 depuis une autre propriété (prop_b) -> OPERATION_ID_REUSED sans aucune fuite
    visit_b = create_visit(
        actor=env["steward_b"],
        prop=env["prop_b"],
        visit_code="V-BETA-OP",
        template=env["template_v1"],
    )
    obs_b = create_observation(
        actor=env["steward_b"],
        prop=env["prop_b"],
        visit=visit_b,
        inspection_point=env["point_c01"],
        severity=ObservationSeverity.RAS,
    )
    with pytest.raises(SyncConflictError) as cross_op_exc:
        sync_update_observation(
            actor=env["steward_b"],
            observation=obs_b,
            expected_revision=1,
            operation_id=op_1,
            note="Tentative cross-property",
        )
    assert cross_op_exc.value.conflict_code == "OPERATION_ID_REUSED"
    assert cross_op_exc.value.entity_id is None
    assert cross_op_exc.value.current_revision is None
    assert cross_op_exc.value.server_state == {}


@pytest.mark.django_db
def test_classic_update_services_require_expected_revision_increment_and_lock_rows(isolated_32c_env):
    """
    Décision 3 : update_visit_content et update_observation incrémentent revision sous SELECT FOR UPDATE,
    exigent expected_revision et détectent les conflits entre bureau (classique) et mobile (synchro).
    """
    env = isolated_32c_env
    visit = create_visit(
        actor=env["steward_a1"],
        prop=env["prop_a"],
        visit_code="V-CLASS-REV",
        template=env["template_v1"],
    )
    obs = create_observation(
        actor=env["steward_a1"],
        prop=env["prop_a"],
        visit=visit,
        inspection_point=env["point_c07"],
        severity=ObservationSeverity.INDICE,
        note="Initial bureau",
    )

    with CaptureQueriesContext(connection) as queries:
        visit = update_visit_content(
            actor=env["steward_a1"],
            visit=visit,
            expected_revision=1,
            owner_summary="Édition bureau rev 2",
        )
    assert visit.revision == 2
    assert any("FOR UPDATE" in q["sql"].upper() and "inspections_visit" in q["sql"] for q in queries)

    # Une édition synchro mobile restée sur rev 1 est refusée sans écrasement
    with pytest.raises(SyncConflictError) as v_exc:
        sync_update_visit(
            actor=env["steward_a2"],
            visit=visit,
            expected_revision=1,
            owner_summary="Édition mobile périmée",
        )
    assert v_exc.value.conflict_code == "REVISION_CONFLICT"
    assert v_exc.value.current_revision == 2

    # Même contrôle optimiste sur update_observation classique
    obs = update_observation(
        actor=env["steward_a1"],
        observation=obs,
        expected_revision=1,
        note="Édition bureau obs rev 2",
    )
    assert obs.revision == 2
    with pytest.raises(SyncConflictError) as o_exc:
        update_observation(
            actor=env["steward_a2"],
            observation=obs,
            expected_revision=1,
            note="Édition concurrente périmée",
        )
    assert o_exc.value.conflict_code == "REVISION_CONFLICT"
    assert o_exc.value.current_revision == 2
    obs.refresh_from_db()
    assert obs.note == "Édition bureau obs rev 2"


@pytest.mark.django_db
def test_sync_operation_receipt_is_append_only_in_django_and_postgres_and_atomic(isolated_32c_env):
    """
    Décision 1 : SyncOperationReceipt est créé dans la même transaction atomique que la mutation,
    verrouillé append-only côté Django ET côté PostgreSQL (trigger BEFORE UPDATE OR DELETE),
    et tout échec du reçu annule intégralement la mutation métier.
    """
    env = isolated_32c_env
    op_id = uuid.uuid4()
    sync_id = uuid.uuid4()

    # 1. Atomicité : si la création du reçu échoue, la Visit n'est PAS persistée
    with (
        patch(
            "apps.inspections.sync._record_sync_receipt",
            side_effect=RuntimeError("Panne simulée sur reçu"),
        ),
        pytest.raises(RuntimeError, match="Panne simulée sur reçu"),
    ):
        sync_create_visit(
            actor=env["steward_a1"],
            prop=env["prop_a"],
            visit_code="V-ROLLBACK-REC",
            template=env["template_v1"],
            client_sync_id=sync_id,
            operation_id=op_id,
        )
    assert not Visit.objects.filter(client_sync_id=sync_id).exists()
    assert not SyncOperationReceipt.objects.filter(operation_id=op_id).exists()

    # 2. Création nominale + vérification des verrous Django et trigger PostgreSQL
    created = sync_create_visit(
        actor=env["steward_a1"],
        prop=env["prop_a"],
        visit_code="V-REC-IMMUT",
        template=env["template_v1"],
        client_sync_id=sync_id,
        operation_id=op_id,
    )
    receipt = SyncOperationReceipt.objects.get(operation_id=op_id)
    assert receipt.target_object_id == created.obj.id
    assert receipt.resulting_revision == 1
    assert len(receipt.payload_sha256) == 64

    # Protections Django append-only
    receipt.payload_sha256 = "0" * 64
    with pytest.raises(ImmutableInspectionAuditError):
        receipt.save()
    with pytest.raises(ImmutableInspectionAuditError):
        receipt.delete()
    with pytest.raises(ImmutableInspectionAuditError):
        SyncOperationReceipt.objects.filter(pk=receipt.pk).update(resulting_revision=99)
    with pytest.raises(ImmutableInspectionAuditError):
        SyncOperationReceipt.objects.filter(pk=receipt.pk).delete()
    with pytest.raises(ImmutableInspectionAuditError):
        SyncOperationReceipt.objects.bulk_update([receipt], ["resulting_revision"])

    # Trigger PostgreSQL direct (SQL brut UPDATE / DELETE)
    with pytest.raises(DatabaseError), transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE inspections_syncoperationreceipt SET resulting_revision = 99 WHERE id = %s",
                [str(receipt.id)],
            )
    with pytest.raises(DatabaseError), transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(
                "DELETE FROM inspections_syncoperationreceipt WHERE id = %s",
                [str(receipt.id)],
            )

    # Contrainte PostgreSQL : sha256 invalide rejeté en base
    with pytest.raises(IntegrityError), transaction.atomic():
        SyncOperationReceipt.objects.create(
            operation_id=uuid.uuid4(),
            entity_type="VISIT",
            operation_type="CREATE",
            property=env["prop_a"],
            target_object_id=created.obj.id,
            actor=env["steward_a1"],
            payload_sha256="not-a-sha256",
            resulting_revision=1,
        )


@pytest.mark.django_db
def test_batch_handles_clock_skew_conflict_without_losing_capture_and_resumes_cleanly(
    isolated_32c_env,
):
    """
    Décision 2 : dans un lot, une capture avec CLOCK_SKEW retourne un conflit structuré récupérable
    sans bloquer les autres items ni perdre la capture, qui réussit après correction d'horloge.
    """
    env = isolated_32c_env
    visit = create_visit(
        actor=env["steward_a1"],
        prop=env["prop_a"],
        visit_code="V-BATCH-CLOCK",
        template=env["template_v1"],
    )
    ok_sync_id = uuid.uuid4()
    skew_sync_id = uuid.uuid4()
    future_dt = timezone.now() + timedelta(minutes=20)

    batch = sync_visit_batch(
        actor=env["steward_a1"],
        prop=env["prop_a"],
        operations=[
            {
                "entity_type": SyncEntityType.OBSERVATION,
                "action": "CREATE",
                "operation_id": uuid.uuid4(),
                "client_sync_id": ok_sync_id,
                "visit": visit,
                "inspection_point": env["point_c01"],
                "severity": ObservationSeverity.RAS,
                "note": "Capture valide",
                "client_captured_at": timezone.now() - timedelta(minutes=2),
            },
            {
                "entity_type": SyncEntityType.OBSERVATION,
                "action": "CREATE",
                "operation_id": uuid.uuid4(),
                "client_sync_id": skew_sync_id,
                "visit": visit,
                "inspection_point": env["point_c07"],
                "severity": ObservationSeverity.DEFECT,
                "note": "Capture horloge avancée",
                "client_captured_at": future_dt,
            },
        ],
    )
    assert batch.has_conflicts is True
    assert batch.results[0].status == SyncOutcome.CREATED
    assert batch.results[1].status == SyncOutcome.CONFLICT
    assert batch.results[1].conflict_code == "CLOCK_SKEW"
    assert batch.results[1].server_state["retryable_after_correction"] is True

    # Nouvelle soumission après correction locale d'horloge -> succès sans doublon
    resumed = sync_visit_batch(
        actor=env["steward_a1"],
        prop=env["prop_a"],
        operations=[
            {
                "entity_type": SyncEntityType.OBSERVATION,
                "action": "CREATE",
                "operation_id": uuid.uuid4(),
                "client_sync_id": skew_sync_id,
                "visit": visit,
                "inspection_point": env["point_c07"],
                "severity": ObservationSeverity.DEFECT,
                "note": "Capture horloge avancée",
                "client_captured_at": timezone.now() - timedelta(minutes=1),
            },
        ],
    )
    assert not resumed.has_conflicts
    assert resumed.results[0].status == SyncOutcome.CREATED
    assert Observation.objects.filter(visit=visit).count() == 2


@pytest.mark.django_db
def test_sync_receipt_metadata_allowlist_and_conflict_responses_never_leak_private_data(
    isolated_32c_env,
):
    """
    Partie B (Confidentialité SyncOperationReceipt) :
    - metadata accepte uniquement les métadonnées techniques de la liste blanche et rejette
      notes d'inspection, notes internes, PII, instructions d'accès ou contenu média.
    - Les reçus ne conservent jamais la charge utile brute (uniquement son empreinte SHA-256).
    - Les réponses de conflit ne révèlent aucune donnée confidentielle.
    """
    env = isolated_32c_env
    prop_a = env["prop_a"]
    prop_a.access_instructions = "CODE ALARME CONFIDENTIEL 9876"
    prop_a.save(update_fields=["access_instructions", "updated_at"])

    visit_op_id = uuid.uuid4()
    visit_sync_id = uuid.uuid4()
    created_visit = sync_create_visit(
        actor=env["steward_a1"],
        prop=prop_a,
        visit_code="V-PRIV-001",
        template=env["template_v1"],
        weather_conditions="Nuageux",
        client_sync_id=visit_sync_id,
        operation_id=visit_op_id,
    )
    obs_op_id = uuid.uuid4()
    obs_sync_id = uuid.uuid4()
    created_obs = sync_create_observation(
        actor=env["steward_a1"],
        prop=prop_a,
        visit=created_visit.obj,
        inspection_point=env["point_c07"],
        severity=ObservationSeverity.DEFECT,
        note="CONSTAT FACTUEL PRIVE TOITURE",
        internal_note="NOTE INTERNE ARTEFACT TOP SECRET",
        client_sync_id=obs_sync_id,
        operation_id=obs_op_id,
    )

    # 1. Les reçus ne stockent aucune note ni charge utile brute, seulement payload_sha256
    obs_receipt = SyncOperationReceipt.objects.get(operation_id=obs_op_id)
    assert len(obs_receipt.payload_sha256) == 64
    assert obs_receipt.metadata == {}
    assert "CONSTAT FACTUEL" not in str(obs_receipt.metadata)
    assert "NOTE INTERNE ARTEFACT" not in str(obs_receipt.metadata)
    assert "9876" not in str(obs_receipt.metadata)

    # 2. Validation allow-list : clés interdites rejetées, clés techniques acceptées
    for forbidden_meta in (
        {"note": "Constat d'inspection"},
        {"internal_notes": "Confidentiel Artefact"},
        {"internal_note": "Note secrète"},
        {"access_instructions": "Boîte à clé 1234"},
        {"email": "client@example.com"},
        {"photo_bytes": "base64..."},
        {"payload": {"raw": "data"}},
        {"sync_channel": "x" * 200},
    ):
        with pytest.raises(ValidationError):
            SyncOperationReceipt.objects.create(
                operation_id=uuid.uuid4(),
                entity_type=SyncEntityType.OBSERVATION,
                operation_type="CREATE",
                property=prop_a,
                target_object_id=created_obs.obj.id,
                actor=env["steward_a1"],
                payload_sha256="a" * 64,
                resulting_revision=1,
                metadata=forbidden_meta,
            )

    valid_tech_receipt = SyncOperationReceipt.objects.create(
        operation_id=uuid.uuid4(),
        entity_type=SyncEntityType.MEDIA_PHOTO,
        operation_type="CREATE",
        property=prop_a,
        target_object_id=created_obs.obj.id,
        actor=env["steward_a1"],
        payload_sha256="b" * 64,
        resulting_revision=1,
        metadata={
            "sync_channel": "mobile_offline_queue",
            "media_kind": "PHOTO",
            "mime_type": "image/jpeg",
            "file_size_bytes": 245760,
        },
    )
    assert valid_tech_receipt.metadata["media_kind"] == "PHOTO"

    # 3. Les réponses de conflit n'exposent jamais notes internes, consignes d'accès ni PII
    sync_update_visit(
        actor=env["steward_a1"],
        visit=created_visit.obj,
        expected_revision=1,
        internal_notes="NOTE INTERNE VISITE CONFIDENTIELLE",
        owner_summary="Résumé normal",
    )
    with pytest.raises(SyncConflictError) as v_conflict:
        sync_update_visit(
            actor=env["steward_a2"],
            visit=created_visit.obj,
            expected_revision=1,
            owner_summary="Tentative obsolète",
        )
    assert "internal_notes" not in v_conflict.value.server_state
    assert "NOTE INTERNE VISITE" not in str(v_conflict.value.server_state)
    assert "9876" not in str(v_conflict.value.server_state)
    assert "steward.a1.32c@test.local" not in str(v_conflict.value.server_state)

    with pytest.raises(SyncConflictError) as o_conflict:
        sync_update_observation(
            actor=env["steward_a2"],
            observation=created_obs.obj,
            expected_revision=99,
            note="Tentative obsolète",
        )
    assert "internal_note" not in o_conflict.value.server_state
    assert "NOTE INTERNE ARTEFACT" not in str(o_conflict.value.server_state)
    assert "9876" not in str(o_conflict.value.server_state)


