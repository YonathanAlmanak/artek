"""Tests TDD comportementaux — Sous-cycle 3.2B : Workflow de visite & Snapshots publiés (données isolées)."""

from unittest.mock import patch

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DatabaseError, IntegrityError, connection, transaction
from django.db.models.deletion import ProtectedError
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.accounts.models import PropertyMembership, User
from apps.accounts.services import seed_default_roles
from apps.core.models import GlobalRole, RoleCode, VisibilityLevel
from apps.inspections.models import (
    ImmutableInspectionAuditError,
    Observation,
    ObservationSeverity,
    Visit,
    VisitPublishedSnapshot,
    VisitStatus,
    VisitStatusTransition,
    VisitType,
)
from apps.inspections.policies import (
    get_authorized_observation_or_403,
    get_authorized_visit_or_403,
    get_observation_internal_note_for_user,
    get_visit_internal_notes_for_user,
    observation_queryset_for_user,
    serialize_observation_for_user,
    serialize_visit_for_user,
    serialize_visit_observations_for_user,
    visit_queryset_for_user,
)
from apps.inspections.services import (
    active_points_for_property,
    archive_visit,
    compute_visit_completeness,
    create_observation,
    create_visit,
    get_visit_published_versions,
    get_visit_transition_history,
    reopen_visit_for_correction,
    return_visit_to_progress,
    seed_artec_standard_template,
    start_visit,
    submit_visit_for_review,
    update_observation,
    update_visit_content,
    validate_and_publish_visit,
)
from apps.properties.models import Property


@pytest.fixture
def isolated_32b_env(db):
    """Environnement de test 100 % isolé (sans toucher au dossier pilote)."""
    roles = seed_default_roles()
    template_v1 = seed_artec_standard_template()

    steward_lead_a = User.objects.create_user(
        email="lead.a.32b@test.local",
        first_name="Lead",
        last_name="Alpha",
        global_role=GlobalRole.STEWARD,
    )
    steward_support_a = User.objects.create_user(
        email="support.a.32b@test.local",
        first_name="Support",
        last_name="Alpha",
        global_role=GlobalRole.STEWARD,
    )
    steward_lead_b = User.objects.create_user(
        email="lead.b.32b@test.local",
        first_name="Lead",
        last_name="Beta",
        global_role=GlobalRole.STEWARD,
    )
    owner_a = User.objects.create_user(
        email="owner.a.32b@test.local",
        first_name="Owner",
        last_name="Alpha",
        global_role=GlobalRole.OWNER,
    )
    occupant_a = User.objects.create_user(
        email="occupant.a.32b@test.local",
        first_name="Occupant",
        last_name="Alpha",
        global_role=GlobalRole.OWNER,
    )
    contractor_a = User.objects.create_user(
        email="contractor.a.32b@test.local",
        first_name="Contractor",
        last_name="Alpha",
        global_role=GlobalRole.CONTRACTOR,
    )

    prop_a = Property.objects.create(
        reference_code="P-TEST-32B-ALPHA",
        name="Chalet Workflow Alpha",
        address_line1="101 chemin Alpha",
        municipality="Rawdon",
        active_feature_codes=["D07"],
    )
    prop_b = Property.objects.create(
        reference_code="P-TEST-32B-BETA",
        name="Chalet Workflow Beta",
        address_line1="202 chemin Beta",
        municipality="Sutton",
        active_feature_codes=[],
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

    return {
        "template_v1": template_v1,
        "point_c01": template_v1.points.get(code="C01"),
        "point_c07": template_v1.points.get(code="C07"),
        "point_c15": template_v1.points.get(code="C15"),
        "point_d07": template_v1.points.get(code="D07"),
        "steward_lead_a": steward_lead_a,
        "steward_support_a": steward_support_a,
        "steward_lead_b": steward_lead_b,
        "owner_a": owner_a,
        "occupant_a": occupant_a,
        "contractor_a": contractor_a,
        "prop_a": prop_a,
        "prop_b": prop_b,
    }


@pytest.mark.django_db
def test_nominal_workflow_planned_to_validated_shared_records_transitions_and_controls_visibility(
    isolated_32b_env,
):
    """
    Cycle nominal : PLANNED -> IN_PROGRESS -> TO_REVIEW -> VALIDATED_SHARED.
    Aucun partage avant validation autorisée ; chaque transition est historisée, crée un snapshot
    à la publication et incrémente revision.
    """
    env = isolated_32b_env
    visit = create_visit(
        actor=env["steward_support_a"],
        prop=env["prop_a"],
        visit_code="V-WF-001",
        template=env["template_v1"],
        visit_type=VisitType.BSI,
    )
    assert visit.status == VisitStatus.PLANNED
    assert visit.revision == 1
    assert visit.published_to_owner_at is None
    assert not visit_queryset_for_user(env["owner_a"], env["prop_a"]).filter(pk=visit.pk).exists()

    # 1. Démarrage par l'intendant adjoint (PLANNED -> IN_PROGRESS)
    visit = start_visit(actor=env["steward_support_a"], visit=visit)
    visit.refresh_from_db()
    assert visit.status == VisitStatus.IN_PROGRESS
    assert visit.visited_at is not None
    assert visit.published_to_owner_at is None
    assert visit.revision == 2
    assert not visit_queryset_for_user(env["owner_a"], env["prop_a"]).filter(pk=visit.pk).exists()

    # Saisie d'une observation pendant IN_PROGRESS
    create_observation(
        actor=env["steward_support_a"],
        prop=env["prop_a"],
        visit=visit,
        inspection_point=env["point_c01"],
        severity=ObservationSeverity.RAS,
        note="Façades inspectées sans anomalie.",
    )

    # 2. Soumission à relecture (IN_PROGRESS -> TO_REVIEW) — toujours non partagée
    visit = submit_visit_for_review(actor=env["steward_support_a"], visit=visit)
    visit.refresh_from_db()
    assert visit.status == VisitStatus.TO_REVIEW
    assert visit.published_to_owner_at is None
    assert visit.revision == 3
    assert not visit_queryset_for_user(env["owner_a"], env["prop_a"]).filter(pk=visit.pk).exists()

    # 3. Validation et partage par l'intendant principal (TO_REVIEW -> VALIDATED_SHARED)
    visit = validate_and_publish_visit(actor=env["steward_lead_a"], visit=visit)
    visit.refresh_from_db()
    assert visit.status == VisitStatus.VALIDATED_SHARED
    assert visit.published_to_owner_at is not None
    assert visit.revision == 4
    assert visit_queryset_for_user(env["owner_a"], env["prop_a"]).filter(pk=visit.pk).exists()

    # 4. Historisation complète des 3 transitions et création du snapshot v1
    history = get_visit_transition_history(visit)
    assert len(history) == 3
    assert [(h["from_status"], h["to_status"], h["actor_id"]) for h in history] == [
        (VisitStatus.PLANNED, VisitStatus.IN_PROGRESS, env["steward_support_a"].id),
        (VisitStatus.IN_PROGRESS, VisitStatus.TO_REVIEW, env["steward_support_a"].id),
        (VisitStatus.TO_REVIEW, VisitStatus.VALIDATED_SHARED, env["steward_lead_a"].id),
    ]
    assert [h["visit_revision"] for h in history] == [2, 3, 4]

    versions = get_visit_published_versions(visit)
    assert len(versions) == 1
    assert versions[0]["version_number"] == 1
    assert versions[0]["visit_revision"] == 4


@pytest.mark.django_db
def test_illegal_status_transitions_are_rejected_server_side(isolated_32b_env):
    """Les sauts d'état, sorties d'archive et raccourcis sur visite en correction sont bloqués."""
    env = isolated_32b_env

    planned = create_visit(
        actor=env["steward_lead_a"],
        prop=env["prop_a"],
        visit_code="V-ILL-PLANNED",
        template=env["template_v1"],
    )
    with pytest.raises(ValidationError):
        submit_visit_for_review(actor=env["steward_lead_a"], visit=planned)
    with pytest.raises(ValidationError):
        validate_and_publish_visit(actor=env["steward_lead_a"], visit=planned)

    in_progress = Visit.objects.create(
        visit_code="V-ILL-PROG",
        property=env["prop_a"],
        template=env["template_v1"],
        inspector=env["steward_lead_a"],
        status=VisitStatus.IN_PROGRESS,
        visited_at=timezone.now(),
    )
    with pytest.raises(ValidationError):
        validate_and_publish_visit(actor=env["steward_lead_a"], visit=in_progress)
    with pytest.raises(ValidationError):
        start_visit(actor=env["steward_lead_a"], visit=in_progress)

    validated = Visit.objects.create(
        visit_code="V-ILL-VALID",
        property=env["prop_a"],
        template=env["template_v1"],
        inspector=env["steward_lead_a"],
        status=VisitStatus.VALIDATED_SHARED,
        visited_at=timezone.now(),
        published_to_owner_at=timezone.now(),
    )
    with pytest.raises(ValidationError):
        return_visit_to_progress(actor=env["steward_lead_a"], visit=validated)
    with pytest.raises(ValidationError):
        start_visit(actor=env["steward_lead_a"], visit=validated)

    # Une visite déjà publiée rouverte en TO_REVIEW ne peut ni revenir en IN_PROGRESS ni être archivée
    reopened_published = Visit.objects.create(
        visit_code="V-ILL-REOPENED",
        property=env["prop_a"],
        template=env["template_v1"],
        inspector=env["steward_lead_a"],
        status=VisitStatus.TO_REVIEW,
        visited_at=timezone.now(),
        published_to_owner_at=timezone.now(),
    )
    with pytest.raises(ValidationError):
        return_visit_to_progress(actor=env["steward_lead_a"], visit=reopened_published)
    with pytest.raises(ValidationError):
        archive_visit(actor=env["steward_lead_a"], visit=reopened_published)

    archived = Visit.objects.create(
        visit_code="V-ILL-ARCH",
        property=env["prop_a"],
        template=env["template_v1"],
        inspector=env["steward_lead_a"],
        status=VisitStatus.ARCHIVED,
        published_to_owner_at=None,
    )
    with pytest.raises(ValidationError):
        start_visit(actor=env["steward_lead_a"], visit=archived)
    with pytest.raises(ValidationError):
        validate_and_publish_visit(actor=env["steward_lead_a"], visit=archived)
    with pytest.raises(ValidationError):
        reopen_visit_for_correction(actor=env["steward_lead_a"], visit=archived, reason="Tentative")


@pytest.mark.django_db
def test_only_authorized_validator_can_validate_and_archive_no_auto_share(isolated_32b_env):
    """
    STEWARD_SUPPORT possède conduct_visit mais pas validate_visit :
    il ne peut ni valider/publier ni archiver (même un brouillon).
    """
    env = isolated_32b_env
    visit = Visit.objects.create(
        visit_code="V-RBAC-001",
        property=env["prop_a"],
        template=env["template_v1"],
        inspector=env["steward_support_a"],
        status=VisitStatus.TO_REVIEW,
        visited_at=timezone.now(),
    )

    # STEWARD_SUPPORT bloqué sur validation ET archivage
    with pytest.raises(PermissionDenied):
        validate_and_publish_visit(actor=env["steward_support_a"], visit=visit)
    with pytest.raises(PermissionDenied):
        archive_visit(actor=env["steward_support_a"], visit=visit)

    for forbidden in (
        env["owner_a"],
        env["occupant_a"],
        env["contractor_a"],
        env["steward_lead_b"],
    ):
        with pytest.raises(PermissionDenied):
            validate_and_publish_visit(actor=forbidden, visit=visit)
        with pytest.raises(PermissionDenied):
            archive_visit(actor=forbidden, visit=visit)

    visit.refresh_from_db()
    assert visit.status == VisitStatus.TO_REVIEW
    assert visit.published_to_owner_at is None
    assert not visit_queryset_for_user(env["owner_a"], env["prop_a"]).filter(pk=visit.pk).exists()
    with pytest.raises(PermissionDenied):
        get_authorized_visit_or_403(env["owner_a"], visit.id)


@pytest.mark.django_db
def test_completeness_distinguishes_inspected_not_inspected_and_unrecorded_without_artificial_rows(
    isolated_32b_env,
):
    """
    Distingue explicitement :
    1) Points inspectés (RAS / INDICE / DEFECT / SAFETY),
    2) Points explicitement déclarés NOT_INSPECTED,
    3) Points actifs sans aucune observation enregistrée.
    Ne crée jamais d'observations artificielles et fige le bilan dans le snapshot publié.
    """
    env = isolated_32b_env
    expected_active = list(
        active_points_for_property(template=env["template_v1"], prop=env["prop_a"])
    )
    assert len(expected_active) == 24

    visit = Visit.objects.create(
        visit_code="V-COMP-001",
        property=env["prop_a"],
        template=env["template_v1"],
        inspector=env["steward_lead_a"],
        status=VisitStatus.TO_REVIEW,
        visited_at=timezone.now(),
    )
    create_observation(
        actor=env["steward_lead_a"],
        prop=env["prop_a"],
        visit=visit,
        inspection_point=env["point_c01"],
        severity=ObservationSeverity.RAS,
        note="Façades saines.",
    )
    create_observation(
        actor=env["steward_lead_a"],
        prop=env["prop_a"],
        visit=visit,
        inspection_point=env["point_c15"],
        severity=ObservationSeverity.INDICE,
        note="Chauffe-eau âgé de 9 ans.",
    )
    create_observation(
        actor=env["steward_lead_a"],
        prop=env["prop_a"],
        visit=visit,
        inspection_point=env["point_c07"],
        severity=ObservationSeverity.NOT_INSPECTED,
        note="Toiture enneigée, inspection reportée.",
    )

    summary = compute_visit_completeness(visit)
    assert summary["expected_points_count"] == 24
    assert summary["inspected_points_count"] == 2
    assert summary["uninspected_points_count"] == 1
    assert summary["explicitly_not_inspected_codes"] == ["C07"]
    assert summary["unrecorded_points_count"] == 21
    assert "D07" in summary["unrecorded_point_codes"]
    assert "C01" not in summary["unrecorded_point_codes"]
    assert "C07" not in summary["unrecorded_point_codes"]
    assert "C15" not in summary["unrecorded_point_codes"]
    assert summary["incomplete_points_count"] == 22
    assert summary["is_complete"] is False
    assert summary["has_uninspected_points"] is True

    visit = validate_and_publish_visit(actor=env["steward_lead_a"], visit=visit)
    assert Observation.objects.filter(visit=visit).count() == 3

    owner_payload = serialize_visit_for_user(env["owner_a"], visit)
    assert owner_payload["is_complete"] is False
    assert owner_payload["has_uninspected_points"] is True
    assert owner_payload["expected_points_count"] == 24
    assert owner_payload["inspected_points_count"] == 2
    assert owner_payload["uninspected_points_count"] == 1
    assert owner_payload["unrecorded_points_count"] == 21
    assert owner_payload["incomplete_points_count"] == 22
    assert owner_payload["explicitly_not_inspected_codes"] == ["C07"]
    assert "D07" in owner_payload["unrecorded_point_codes"]

    # L'ajout ultérieur d'un module (D01) sur la propriété n'altère pas le snapshot historique
    prop_a = env["prop_a"]
    prop_a.active_feature_codes = ["D01", "D07"]
    prop_a.save(update_fields=["active_feature_codes", "updated_at"])

    owner_payload_after = serialize_visit_for_user(env["owner_a"], visit)
    assert owner_payload_after["expected_points_count"] == 24
    assert "D01" not in owner_payload_after["unrecorded_point_codes"]


@pytest.mark.django_db
def test_correction_keeps_v1_visible_to_owner_isolates_draft_and_publishes_v2_with_history(
    isolated_32b_env,
):
    """
    Continuité d'accès propriétaire pendant correction :
    - Le propriétaire ne perd jamais l'accès à une visite déjà publiée.
    - Pendant TO_REVIEW, il consulte toujours le snapshot v1 figé (visite + observations).
    - Les brouillons et nouvelles observations ajoutées en correction restent exclusivement internes.
    - Après revalidation, v2 devient la version publiée, published_to_owner_at reste figé à v1,
      chaque snapshot a son propre published_at et v1 demeure intacte et traçable.
    """
    env = isolated_32b_env
    visit = create_visit(
        actor=env["steward_lead_a"],
        prop=env["prop_a"],
        visit_code="V-CORR-001",
        template=env["template_v1"],
    )
    visit = start_visit(actor=env["steward_lead_a"], visit=visit)
    visit = update_visit_content(
        actor=env["steward_lead_a"],
        visit=visit,
        expected_revision=visit.revision,
        owner_summary="Résumé v1 validé.",
        positive_highlights="Toiture saine v1.",
        internal_notes="Note interne v1 confidentielle.",
    )
    obs_c01 = create_observation(
        actor=env["steward_lead_a"],
        prop=env["prop_a"],
        visit=visit,
        inspection_point=env["point_c01"],
        severity=ObservationSeverity.RAS,
        note="Constat C01 version 1.",
        internal_note="Note interne obs v1.",
    )
    obs_c15 = create_observation(
        actor=env["steward_lead_a"],
        prop=env["prop_a"],
        visit=visit,
        inspection_point=env["point_c15"],
        severity=ObservationSeverity.INDICE,
        note="Constat C15 version 1.",
    )
    visit = submit_visit_for_review(actor=env["steward_lead_a"], visit=visit)
    visit = validate_and_publish_visit(actor=env["steward_lead_a"], visit=visit)

    first_published_at = visit.published_to_owner_at
    assert first_published_at is not None

    # Réouverture interdite pour STEWARD_SUPPORT ou sans motif
    with pytest.raises(PermissionDenied):
        reopen_visit_for_correction(
            actor=env["steward_support_a"], visit=visit, reason="Tentative adjoint"
        )
    with pytest.raises(ValidationError):
        reopen_visit_for_correction(actor=env["steward_lead_a"], visit=visit, reason="   ")

    # Réouverture autorisée (VALIDATED_SHARED -> TO_REVIEW)
    visit = reopen_visit_for_correction(
        actor=env["steward_lead_a"],
        visit=visit,
        reason="Correction recommandation hivernale après retour propriétaire.",
    )
    visit.refresh_from_db()
    assert visit.status == VisitStatus.TO_REVIEW
    assert visit.published_to_owner_at == first_published_at

    # Éditions internes pendant TO_REVIEW (modification visite + obs existante + nouvelle obs brouillon)
    visit = update_visit_content(
        actor=env["steward_lead_a"],
        visit=visit,
        expected_revision=visit.revision,
        owner_summary="BROUILLON V2 NON VALIDÉ",
        positive_highlights="Points positifs v2 en cours.",
    )
    obs_c01 = update_observation(
        actor=env["steward_lead_a"],
        observation=obs_c01,
        expected_revision=obs_c01.revision,
        note="CONSTAT C01 BROUILLON V2",
    )
    obs_draft_d07 = create_observation(
        actor=env["steward_lead_a"],
        prop=env["prop_a"],
        visit=visit,
        inspection_point=env["point_d07"],
        severity=ObservationSeverity.INDICE,
        note="NOUVELLE OBSERVATION BROUILLON D07",
        visibility=VisibilityLevel.OWNER_VISIBLE,
    )

    # 1. CÔTÉ PROPRIÉTAIRE PENDANT CORRECTION : voit toujours v1, zéro fuite des brouillons v2
    assert visit_queryset_for_user(env["owner_a"], env["prop_a"]).filter(pk=visit.pk).exists()
    get_authorized_visit_or_403(env["owner_a"], visit.id)

    owner_visit_during = serialize_visit_for_user(env["owner_a"], visit)
    assert owner_visit_during["status"] == VisitStatus.VALIDATED_SHARED
    assert owner_visit_during["published_version"] == 1
    assert owner_visit_during["owner_summary"] == "Résumé v1 validé."
    assert "BROUILLON V2" not in str(owner_visit_during)
    assert "internal_notes" not in owner_visit_during

    owner_obs_list_during = serialize_visit_observations_for_user(env["owner_a"], visit)
    assert [o["id"] for o in owner_obs_list_during] == [str(obs_c01.id), str(obs_c15.id)]
    assert owner_obs_list_during[0]["note"] == "Constat C01 version 1."
    assert "BROUILLON" not in str(owner_obs_list_during)

    owner_obs_c01_during = serialize_observation_for_user(env["owner_a"], obs_c01)
    assert owner_obs_c01_during["note"] == "Constat C01 version 1."
    assert "internal_note" not in owner_obs_c01_during

    # La nouvelle observation brouillon est bloquée (403) au propriétaire avant revalidation
    with pytest.raises(PermissionDenied):
        get_authorized_observation_or_403(env["owner_a"], obs_draft_d07.id)
    with pytest.raises(PermissionDenied):
        serialize_observation_for_user(env["owner_a"], obs_draft_d07)

    # 2. CÔTÉ INTENDANT PENDANT CORRECTION : voit la copie de travail en cours + indicateur correction
    steward_visit_during = serialize_visit_for_user(env["steward_lead_a"], visit)
    assert steward_visit_during["status"] == VisitStatus.TO_REVIEW
    assert steward_visit_during["is_under_correction"] is True
    assert steward_visit_during["published_version"] == 1
    assert steward_visit_during["owner_summary"] == "BROUILLON V2 NON VALIDÉ"
    assert steward_visit_during["internal_notes"] == "Note interne v1 confidentielle."

    steward_obs_during = serialize_visit_observations_for_user(env["steward_lead_a"], visit)
    assert len(steward_obs_during) == 3

    # 3. REVALIDATION -> v2 publiée ; published_to_owner_at reste la date de 1re publication
    visit = validate_and_publish_visit(
        actor=env["steward_lead_a"], visit=visit, reason="Revalidation v2 après correction."
    )
    visit.refresh_from_db()
    assert visit.status == VisitStatus.VALIDATED_SHARED
    assert visit.published_to_owner_at == first_published_at

    owner_visit_v2 = serialize_visit_for_user(env["owner_a"], visit)
    assert owner_visit_v2["published_version"] == 2
    assert owner_visit_v2["owner_summary"] == "BROUILLON V2 NON VALIDÉ"
    assert owner_visit_v2["inspected_points_count"] == 3

    owner_obs_list_v2 = serialize_visit_observations_for_user(env["owner_a"], visit)
    assert [o["id"] for o in owner_obs_list_v2] == [
        str(obs_c01.id),
        str(obs_c15.id),
        str(obs_draft_d07.id),
    ]
    assert owner_obs_list_v2[0]["note"] == "CONSTAT C01 BROUILLON V2"
    assert owner_obs_list_v2[2]["note"] == "NOUVELLE OBSERVATION BROUILLON D07"

    # 4. Les deux snapshots (v1 et v2) restent intacts et traçables avec leurs propres published_at
    versions = get_visit_published_versions(visit)
    assert len(versions) == 2
    assert [v["version_number"] for v in versions] == [1, 2]
    assert versions[0]["visit_payload"]["owner_summary"] == "Résumé v1 validé."
    assert len(versions[0]["observations_payload"]) == 2
    assert versions[1]["visit_payload"]["owner_summary"] == "BROUILLON V2 NON VALIDÉ"
    assert len(versions[1]["observations_payload"]) == 3
    assert versions[1]["published_at"] >= versions[0]["published_at"]


@pytest.mark.django_db
def test_direct_save_locks_on_published_and_archived_visits_and_observations(isolated_32b_env):
    """
    Option B : Visit.save() et Observation.save() empêchent toute modification directe ordinaire
    d'une visite VALIDATED_SHARED ou ARCHIVED ainsi que l'ajout, la modification ou le détachement
    de ses observations.
    """
    env = isolated_32b_env
    visit = create_visit(
        actor=env["steward_lead_a"],
        prop=env["prop_a"],
        visit_code="V-SAVE-LOCK",
        template=env["template_v1"],
    )
    obs = create_observation(
        actor=env["steward_lead_a"],
        prop=env["prop_a"],
        visit=visit,
        inspection_point=env["point_c01"],
        severity=ObservationSeverity.RAS,
        note="Constat figé.",
    )

    # Changement direct de statut sur Visit.save() hors workflow -> bloqué
    visit.status = VisitStatus.VALIDATED_SHARED
    visit.published_to_owner_at = timezone.now()
    with pytest.raises(ValidationError):
        visit.save()
    visit.refresh_from_db()

    # Mise en VALIDATED_SHARED en base pour tester les verrous save() directs
    Visit.objects.filter(pk=visit.pk).update(
        status=VisitStatus.VALIDATED_SHARED,
        visited_at=timezone.now(),
        published_to_owner_at=timezone.now(),
    )
    visit.refresh_from_db()

    # 1. Visit.save() direct bloqué sur VALIDATED_SHARED
    visit.owner_summary = "Contournement direct save()"
    with pytest.raises(ValidationError):
        visit.save()
    visit.refresh_from_db()

    # 2. Services de contenu bloqués sur VALIDATED_SHARED
    with pytest.raises(ValidationError):
        update_visit_content(
            actor=env["steward_lead_a"],
            visit=visit,
            expected_revision=visit.revision,
            owner_summary="Via service",
        )
    with pytest.raises(ValidationError):
        update_observation(
            actor=env["steward_lead_a"],
            observation=obs,
            expected_revision=obs.revision,
            note="Via service",
        )

    # 3. Observation.save() direct bloqué (création, modification, détachement)
    with pytest.raises(ValidationError):
        Observation.objects.create(
            property=env["prop_a"],
            visit=visit,
            inspection_point=env["point_c15"],
            severity=ObservationSeverity.INDICE,
            author=env["steward_lead_a"],
        )
    obs.note = "Modification directe obs.save()"
    with pytest.raises(ValidationError):
        obs.save()
    obs.refresh_from_db()

    obs.visit = None
    with pytest.raises(ValidationError):
        obs.save()
    obs.refresh_from_db()
    assert obs.visit_id == visit.id

    # 4. Mêmes verrous sur ARCHIVED
    Visit.objects.filter(pk=visit.pk).update(status=VisitStatus.ARCHIVED)
    visit.refresh_from_db()
    visit.owner_summary = "Modification sur archive"
    with pytest.raises(ValidationError):
        visit.save()
    obs.note = "Modification obs sur archive"
    with pytest.raises(ValidationError):
        obs.save()


@pytest.mark.django_db
def test_archiving_never_publishes_and_locks_visit(isolated_32b_env):
    """
    Archiver une visite non publiée ne la publie jamais.
    Archiver une visite publiée conserve sa consultation archive et verrouille toute mutation.
    """
    env = isolated_32b_env

    unpublished = Visit.objects.create(
        visit_code="V-ARCH-UNPUB-32B",
        property=env["prop_a"],
        template=env["template_v1"],
        inspector=env["steward_lead_a"],
        status=VisitStatus.TO_REVIEW,
        visited_at=timezone.now(),
        published_to_owner_at=None,
    )
    archived_unpub = archive_visit(
        actor=env["steward_lead_a"], visit=unpublished, reason="Visite annulée après report météo."
    )
    archived_unpub.refresh_from_db()
    assert archived_unpub.status == VisitStatus.ARCHIVED
    assert archived_unpub.published_to_owner_at is None
    assert not visit_queryset_for_user(env["owner_a"], env["prop_a"]).filter(pk=archived_unpub.pk).exists()
    with pytest.raises(PermissionDenied):
        get_authorized_visit_or_403(env["owner_a"], archived_unpub.id)

    published = Visit.objects.create(
        visit_code="V-ARCH-PUB-32B",
        property=env["prop_a"],
        template=env["template_v1"],
        inspector=env["steward_lead_a"],
        status=VisitStatus.VALIDATED_SHARED,
        visited_at=timezone.now(),
        published_to_owner_at=timezone.now(),
    )
    archived_pub = archive_visit(
        actor=env["steward_lead_a"], visit=published, reason="Clôture annuelle du dossier."
    )
    archived_pub.refresh_from_db()
    assert archived_pub.status == VisitStatus.ARCHIVED
    assert archived_pub.published_to_owner_at is not None
    assert visit_queryset_for_user(env["owner_a"], env["prop_a"]).filter(pk=archived_pub.pk).exists()

    with pytest.raises(ValidationError):
        update_visit_content(
            actor=env["steward_lead_a"],
            visit=archived_pub,
            expected_revision=archived_pub.revision,
            owner_summary="Modif archive",
        )
    with pytest.raises(ValidationError):
        create_observation(
            actor=env["steward_lead_a"],
            prop=env["prop_a"],
            visit=archived_pub,
            inspection_point=env["point_c01"],
            severity=ObservationSeverity.RAS,
        )


@pytest.mark.django_db
def test_validating_visit_never_exposes_internal_notes_or_promotes_internal_observations(
    isolated_32b_env,
):
    """
    La validation/publication d'une visite ne diffuse ni ne stocke jamais dans les snapshots
    Visit.internal_notes, Observation.internal_note, ni les observations INTERNAL_ONLY.
    """
    env = isolated_32b_env
    visit = Visit.objects.create(
        visit_code="V-CONF-32B",
        property=env["prop_a"],
        template=env["template_v1"],
        inspector=env["steward_lead_a"],
        status=VisitStatus.TO_REVIEW,
        visited_at=timezone.now(),
        owner_summary="Synthèse rassurante pour le propriétaire.",
        internal_notes="SECRET VISITE 32B — CONFIDENTIEL ARTEFACT",
    )
    shared_obs = create_observation(
        actor=env["steward_lead_a"],
        prop=env["prop_a"],
        visit=visit,
        inspection_point=env["point_c01"],
        severity=ObservationSeverity.RAS,
        note="Façades en très bon état.",
        internal_note="SECRET OBS PARTAGEE 32B",
        visibility=VisibilityLevel.OWNER_VISIBLE,
    )
    internal_obs = create_observation(
        actor=env["steward_lead_a"],
        prop=env["prop_a"],
        visit=visit,
        inspection_point=env["point_c15"],
        severity=ObservationSeverity.INDICE,
        note="Remarque strictement interne Artefact.",
        internal_note="SECRET OBS INTERNE 32B",
        visibility=VisibilityLevel.INTERNAL_ONLY,
    )

    visit = validate_and_publish_visit(actor=env["steward_lead_a"], visit=visit)
    visit.refresh_from_db()
    internal_obs.refresh_from_db()

    assert visit.status == VisitStatus.VALIDATED_SHARED
    assert visit.published_to_owner_at is not None
    assert internal_obs.visibility == VisibilityLevel.INTERNAL_ONLY

    # Aucune note interne ni observation INTERNAL_ONLY dans le snapshot publié en base
    versions = get_visit_published_versions(visit)
    assert len(versions) == 1
    assert "internal_notes" not in versions[0]["visit_payload"]
    assert "SECRET VISITE 32B" not in str(versions[0])
    assert "SECRET OBS PARTAGEE 32B" not in str(versions[0])
    assert "SECRET OBS INTERNE 32B" not in str(versions[0])
    assert str(internal_obs.id) not in str(versions[0]["observations_payload"])

    owner_visit = serialize_visit_for_user(env["owner_a"], visit)
    assert "internal_notes" not in owner_visit
    assert "SECRET VISITE 32B" not in str(owner_visit)

    owner_obs = serialize_observation_for_user(env["owner_a"], shared_obs)
    assert "internal_note" not in owner_obs
    assert "SECRET OBS PARTAGEE 32B" not in str(owner_obs)

    assert set(observation_queryset_for_user(env["owner_a"], visit).values_list("id", flat=True)) == {
        shared_obs.id
    }
    with pytest.raises(PermissionDenied):
        get_authorized_observation_or_403(env["owner_a"], internal_obs.id)

    for forbidden in (
        env["owner_a"],
        env["occupant_a"],
        env["contractor_a"],
        env["steward_lead_b"],
    ):
        with pytest.raises(PermissionDenied):
            get_visit_internal_notes_for_user(forbidden, visit)
        with pytest.raises(PermissionDenied):
            get_observation_internal_note_for_user(forbidden, shared_obs)

    history = get_visit_transition_history(visit)
    assert len(history) == 1
    assert "SECRET VISITE 32B" not in str(history)


@pytest.mark.django_db
def test_return_to_progress_from_to_review_preserves_unpublished_state(isolated_32b_env):
    """Avant première publication, une visite TO_REVIEW peut retourner en IN_PROGRESS avec trace."""
    env = isolated_32b_env
    visit = Visit.objects.create(
        visit_code="V-RET-32B",
        property=env["prop_a"],
        template=env["template_v1"],
        inspector=env["steward_support_a"],
        status=VisitStatus.TO_REVIEW,
        visited_at=timezone.now(),
        published_to_owner_at=None,
    )

    visit = return_visit_to_progress(
        actor=env["steward_lead_a"],
        visit=visit,
        reason="Photos complémentaires entretoit à ajouter.",
    )
    visit.refresh_from_db()
    assert visit.status == VisitStatus.IN_PROGRESS
    assert visit.published_to_owner_at is None
    assert visit.revision == 2
    assert not visit_queryset_for_user(env["owner_a"], env["prop_a"]).filter(pk=visit.pk).exists()

    history = get_visit_transition_history(visit)
    assert len(history) == 1
    assert history[0]["from_status"] == VisitStatus.TO_REVIEW
    assert history[0]["to_status"] == VisitStatus.IN_PROGRESS
    assert history[0]["reason"] == "Photos complémentaires entretoit à ajouter."


@pytest.mark.django_db
def test_validate_and_publish_uses_select_for_update_and_rejects_stale_double_validation(
    isolated_32b_env,
):
    """
    Précision 5 : validate_and_publish_visit verrouille la ligne Visit avec SELECT ... FOR UPDATE
    et rejette une seconde validation sur une instance Visit obsolète.
    """
    env = isolated_32b_env
    visit = Visit.objects.create(
        visit_code="V-LOCK-CONC",
        property=env["prop_a"],
        template=env["template_v1"],
        inspector=env["steward_lead_a"],
        status=VisitStatus.TO_REVIEW,
        visited_at=timezone.now(),
    )
    stale_copy = Visit.objects.get(pk=visit.pk)

    with CaptureQueriesContext(connection) as queries:
        validated = validate_and_publish_visit(actor=env["steward_lead_a"], visit=visit)

    assert validated.status == VisitStatus.VALIDATED_SHARED
    assert any(
        "FOR UPDATE" in q["sql"].upper() and "inspections_visit" in q["sql"]
        for q in queries
    ), "validate_and_publish_visit doit exécuter SELECT ... FOR UPDATE sur inspections_visit."

    # Une seconde validation concurrente depuis une copie obsolète encore en TO_REVIEW échoue
    with pytest.raises(ValidationError):
        validate_and_publish_visit(actor=env["steward_lead_a"], visit=stale_copy)

    assert len(get_visit_published_versions(validated)) == 1


@pytest.mark.django_db
def test_failed_publication_rolls_back_atomically_without_partial_snapshot_or_transition(
    isolated_32b_env,
):
    """
    Précisions 4 & 9 : toute erreur survenant au milieu de la publication annule intégralement
    la transaction (statut inchangé, aucun snapshot partiel, aucune transition orpheline).
    """
    env = isolated_32b_env
    visit = Visit.objects.create(
        visit_code="V-ATOMIC-001",
        property=env["prop_a"],
        template=env["template_v1"],
        inspector=env["steward_lead_a"],
        status=VisitStatus.TO_REVIEW,
        visited_at=timezone.now(),
    )

    with (
        patch(
            "apps.inspections.services._record_visit_transition",
            side_effect=RuntimeError("Panne simulée en fin de publication"),
        ),
        pytest.raises(RuntimeError, match="Panne simulée"),
    ):
        validate_and_publish_visit(actor=env["steward_lead_a"], visit=visit)

    visit.refresh_from_db()
    assert visit.status == VisitStatus.TO_REVIEW
    assert visit.published_to_owner_at is None
    assert visit.revision == 1
    assert get_visit_published_versions(visit) == []
    assert get_visit_transition_history(visit) == []

    # Même garantie atomique si une panne survient lors de la création du snapshot
    with (
        patch.object(
            VisitPublishedSnapshot.objects,
            "create",
            side_effect=RuntimeError("Panne simulée sur snapshot"),
        ),
        pytest.raises(RuntimeError, match="Panne simulée sur snapshot"),
    ):
        validate_and_publish_visit(actor=env["steward_lead_a"], visit=visit)

    visit.refresh_from_db()
    assert visit.status == VisitStatus.TO_REVIEW
    assert visit.published_to_owner_at is None
    assert visit.revision == 1
    assert get_visit_published_versions(visit) == []
    assert get_visit_transition_history(visit) == []


@pytest.mark.django_db
def test_transitions_and_snapshots_are_strictly_append_only_in_django_and_postgres(
    isolated_32b_env,
):
    """
    Décision 3 : VisitStatusTransition et VisitPublishedSnapshot sont strictement append-only
    côté Django (save, delete, QuerySet.update/delete, bulk_update) ET côté PostgreSQL
    via triggers BEFORE UPDATE OR DELETE.
    """
    env = isolated_32b_env
    visit = create_visit(
        actor=env["steward_lead_a"],
        prop=env["prop_a"],
        visit_code="V-IMMUT-001",
        template=env["template_v1"],
    )
    visit = start_visit(actor=env["steward_lead_a"], visit=visit)
    visit = submit_visit_for_review(actor=env["steward_lead_a"], visit=visit)
    visit = validate_and_publish_visit(actor=env["steward_lead_a"], visit=visit)

    transition = VisitStatusTransition.objects.filter(visit=visit).first()
    snapshot = VisitPublishedSnapshot.objects.filter(visit=visit).first()
    assert transition is not None
    assert snapshot is not None

    # 1. Protections Django sur VisitStatusTransition
    transition.reason = "Altération illégale"
    with pytest.raises(ImmutableInspectionAuditError):
        transition.save()
    with pytest.raises(ImmutableInspectionAuditError):
        transition.delete()
    with pytest.raises(ImmutableInspectionAuditError):
        VisitStatusTransition.objects.filter(pk=transition.pk).update(reason="Bulk")
    with pytest.raises(ImmutableInspectionAuditError):
        VisitStatusTransition.objects.filter(pk=transition.pk).delete()
    with pytest.raises(ImmutableInspectionAuditError):
        VisitStatusTransition.objects.bulk_update([transition], ["reason"])

    # 2. Triggers PostgreSQL directs (SQL brut UPDATE / DELETE) sur VisitStatusTransition
    with pytest.raises(DatabaseError), transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE inspections_visitstatustransition SET reason = %s WHERE id = %s",
                ["Falsification SQL", str(transition.id)],
            )
    with pytest.raises(DatabaseError), transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(
                "DELETE FROM inspections_visitstatustransition WHERE id = %s",
                [str(transition.id)],
            )

    # 3. Protections Django sur VisitPublishedSnapshot
    snapshot.reason = "Altération snapshot"
    with pytest.raises(ImmutableInspectionAuditError):
        snapshot.save()
    with pytest.raises(ImmutableInspectionAuditError):
        snapshot.delete()
    with pytest.raises(ImmutableInspectionAuditError):
        VisitPublishedSnapshot.objects.filter(pk=snapshot.pk).update(reason="Bulk")
    with pytest.raises(ImmutableInspectionAuditError):
        VisitPublishedSnapshot.objects.filter(pk=snapshot.pk).delete()
    with pytest.raises(ImmutableInspectionAuditError):
        VisitPublishedSnapshot.objects.bulk_update([snapshot], ["reason"])

    # 4. Triggers PostgreSQL directs (SQL brut UPDATE / DELETE) sur VisitPublishedSnapshot
    with pytest.raises(DatabaseError), transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE inspections_visitpublishedsnapshot SET reason = %s WHERE id = %s",
                ["Falsification SQL snapshot", str(snapshot.id)],
            )
    with pytest.raises(DatabaseError), transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(
                "DELETE FROM inspections_visitpublishedsnapshot WHERE id = %s",
                [str(snapshot.id)],
            )

    # 5. PROTECT empêche de supprimer une visite liée à ses transitions/snapshots
    with pytest.raises(ProtectedError):
        visit.delete()


@pytest.mark.django_db
def test_postgres_constraints_for_workflow_snapshots_and_complete_visit_24_of_24(
    isolated_32b_env,
):
    """
    Vérifie les contraintes PostgreSQL de la migration 0003 ainsi que le cas miroir d'une visite
    exhaustive (24/24 points actifs évalués -> is_complete=True) et l'isolation d'une bascule
    de visibilité en brouillon pendant correction.
    """
    env = isolated_32b_env

    # 1. Contrainte PostgreSQL : PLANNED / IN_PROGRESS interdit published_to_owner_at non NULL
    with pytest.raises(IntegrityError), transaction.atomic():
        Visit.objects.create(
            visit_code="V-PG-DRAFT-PUB",
            property=env["prop_a"],
            template=env["template_v1"],
            inspector=env["steward_lead_a"],
            status=VisitStatus.IN_PROGRESS,
            published_to_owner_at=timezone.now(),
        )

    # 2. Visite exhaustive : tous les 24 points actifs (23 CORE + D07) évalués
    full_visit = create_visit(
        actor=env["steward_lead_a"],
        prop=env["prop_a"],
        visit_code="V-FULL-24",
        template=env["template_v1"],
    )
    full_visit = start_visit(actor=env["steward_lead_a"], visit=full_visit)
    active_points = list(
        active_points_for_property(template=env["template_v1"], prop=env["prop_a"])
    )
    assert len(active_points) == 24
    first_obs = None
    for point in active_points:
        obs = create_observation(
            actor=env["steward_lead_a"],
            prop=env["prop_a"],
            visit=full_visit,
            inspection_point=point,
            severity=ObservationSeverity.RAS,
            note=f"Point {point.code} conforme.",
        )
        if first_obs is None:
            first_obs = obs

    full_visit = submit_visit_for_review(actor=env["steward_lead_a"], visit=full_visit)
    full_visit = validate_and_publish_visit(actor=env["steward_lead_a"], visit=full_visit)

    owner_full = serialize_visit_for_user(env["owner_a"], full_visit)
    assert owner_full["expected_points_count"] == 24
    assert owner_full["inspected_points_count"] == 24
    assert owner_full["uninspected_points_count"] == 0
    assert owner_full["unrecorded_points_count"] == 0
    assert owner_full["incomplete_points_count"] == 0
    assert owner_full["is_complete"] is True
    assert owner_full["has_uninspected_points"] is False

    # 3. Contrainte PostgreSQL : réouverture sans motif bloquée en base même hors service
    with pytest.raises(IntegrityError), transaction.atomic():
        VisitStatusTransition.objects.create(
            visit=full_visit,
            from_status=VisitStatus.VALIDATED_SHARED,
            to_status=VisitStatus.TO_REVIEW,
            actor=env["steward_lead_a"],
            reason="",
            visit_revision=99,
        )

    # 4. Contrainte PostgreSQL : doublon (visit, version_number) sur snapshot bloqué
    with pytest.raises(IntegrityError), transaction.atomic():
        VisitPublishedSnapshot.objects.create(
            visit=full_visit,
            version_number=1,
            visit_revision=99,
            published_by=env["steward_lead_a"],
            visit_payload={},
            observations_payload=[],
        )

    # 5. Pendant correction, même si l'intendant passe une observation v1 en INTERNAL_ONLY en brouillon,
    #    le propriétaire continue de consulter la version v1 autonome figée jusqu'à revalidation.
    full_visit = reopen_visit_for_correction(
        actor=env["steward_lead_a"], visit=full_visit, reason="Révision ponctuelle C01."
    )
    assert first_obs is not None
    update_observation(
        actor=env["steward_lead_a"],
        observation=first_obs,
        expected_revision=first_obs.revision,
        visibility=VisibilityLevel.INTERNAL_ONLY,
        note="Passage en brouillon interne temporaire",
    )
    owner_obs_v1 = serialize_observation_for_user(env["owner_a"], first_obs)
    assert owner_obs_v1["note"] == "Point C01 conforme."
    assert owner_obs_v1["visibility"] == VisibilityLevel.OWNER_VISIBLE
