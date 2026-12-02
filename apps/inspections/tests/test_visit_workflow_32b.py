"""Tests TDD comportementaux — Sous-cycle 3.2B : Workflow de visite (données isolées)."""

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone

from apps.accounts.models import PropertyMembership, User
from apps.accounts.services import seed_default_roles
from apps.core.models import GlobalRole, RoleCode, VisibilityLevel
from apps.inspections.models import (
    Observation,
    ObservationSeverity,
    Visit,
    VisitStatus,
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
    visit_queryset_for_user,
)
from apps.inspections.services import (
    active_points_for_property,
    archive_visit,
    compute_visit_completeness,
    create_observation,
    create_visit,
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
    Aucun partage avant validation autorisée ; chaque transition est historisée et incrémente revision.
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

    # 4. Historisation complète des 3 transitions
    history = get_visit_transition_history(visit)
    assert len(history) == 3
    assert [(h["from_status"], h["to_status"], h["actor_id"]) for h in history] == [
        (VisitStatus.PLANNED, VisitStatus.IN_PROGRESS, env["steward_support_a"].id),
        (VisitStatus.IN_PROGRESS, VisitStatus.TO_REVIEW, env["steward_support_a"].id),
        (VisitStatus.TO_REVIEW, VisitStatus.VALIDATED_SHARED, env["steward_lead_a"].id),
    ]
    assert [h["visit_revision"] for h in history] == [2, 3, 4]


@pytest.mark.django_db
def test_illegal_status_transitions_are_rejected_server_side(isolated_32b_env):
    """Les sauts d'état et sorties d'état terminal sont strictement bloqués côté serveur."""
    env = isolated_32b_env

    planned = create_visit(
        actor=env["steward_lead_a"],
        prop=env["prop_a"],
        visit_code="V-ILL-PLANNED",
        template=env["template_v1"],
    )
    # PLANNED -> TO_REVIEW interdit
    with pytest.raises(ValidationError):
        submit_visit_for_review(actor=env["steward_lead_a"], visit=planned)
    # PLANNED -> VALIDATED_SHARED interdit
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
    # IN_PROGRESS -> VALIDATED_SHARED interdit (doit passer par TO_REVIEW)
    with pytest.raises(ValidationError):
        validate_and_publish_visit(actor=env["steward_lead_a"], visit=in_progress)
    # IN_PROGRESS -> IN_PROGRESS interdit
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
    # VALIDATED_SHARED -> IN_PROGRESS direct interdit (il faut passer par reopen_visit_for_correction)
    with pytest.raises(ValidationError):
        return_visit_to_progress(actor=env["steward_lead_a"], visit=validated)
    with pytest.raises(ValidationError):
        start_visit(actor=env["steward_lead_a"], visit=validated)

    archived = Visit.objects.create(
        visit_code="V-ILL-ARCH",
        property=env["prop_a"],
        template=env["template_v1"],
        inspector=env["steward_lead_a"],
        status=VisitStatus.ARCHIVED,
        published_to_owner_at=None,
    )
    # ARCHIVED est terminal : aucune transition sortante autorisée
    with pytest.raises(ValidationError):
        start_visit(actor=env["steward_lead_a"], visit=archived)
    with pytest.raises(ValidationError):
        validate_and_publish_visit(actor=env["steward_lead_a"], visit=archived)
    with pytest.raises(ValidationError):
        reopen_visit_for_correction(actor=env["steward_lead_a"], visit=archived, reason="Tentative")


@pytest.mark.django_db
def test_only_authorized_validator_can_validate_and_publish_no_auto_share(isolated_32b_env):
    """
    STEWARD_SUPPORT possède conduct_visit mais pas validate_visit : il ne peut pas publier.
    OWNER, OCCUPANT, CONTRACTOR et un intendant d'une autre propriété sont bloqués sur toutes transitions.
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

    # STEWARD_SUPPORT ne détient pas PERM_VALIDATE_VISIT -> PermissionDenied
    with pytest.raises(PermissionDenied):
        validate_and_publish_visit(actor=env["steward_support_a"], visit=visit)

    # Tous les autres profils non habilités à valider -> PermissionDenied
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
    Ne crée jamais d'observations artificielles et fige le bilan à la validation.
    """
    env = isolated_32b_env
    # prop_a a D07 actif -> 23 CORE + 1 MODULE = 24 points actifs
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

    # 1. Calcul du bilan avant validation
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

    # 2. Validation autorisée même incomplète, SANS créer d'observations artificielles
    visit = validate_and_publish_visit(actor=env["steward_lead_a"], visit=visit)
    assert Observation.objects.filter(visit=visit).count() == 3

    # 3. Le rapport partagé au propriétaire signale explicitement l'incomplétude et les 2 causes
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

    # 4. Une évolution ultérieure du profil de la propriété (ajout D01) n'altère pas le bilan validé
    prop_a = env["prop_a"]
    prop_a.active_feature_codes = ["D01", "D07"]
    prop_a.save(update_fields=["active_feature_codes", "updated_at"])

    owner_payload_after = serialize_visit_for_user(env["owner_a"], visit)
    assert owner_payload_after["expected_points_count"] == 24
    assert "D01" not in owner_payload_after["unrecorded_point_codes"]


@pytest.mark.django_db
def test_published_visit_cannot_be_silently_modified_and_correction_preserves_history(
    isolated_32b_env,
):
    """
    Une visite publiée est verrouillée contre toute modification silencieuse.
    Une correction exige une réouverture tracée avec motif, puis une nouvelle validation.
    """
    env = isolated_32b_env
    visit = create_visit(
        actor=env["steward_lead_a"],
        prop=env["prop_a"],
        visit_code="V-LOCK-001",
        template=env["template_v1"],
    )
    obs = create_observation(
        actor=env["steward_lead_a"],
        prop=env["prop_a"],
        visit=visit,
        inspection_point=env["point_c01"],
        severity=ObservationSeverity.RAS,
        note="Constat initial validé.",
    )
    first_published_at = timezone.now()
    Visit.objects.filter(pk=visit.pk).update(
        status=VisitStatus.VALIDATED_SHARED,
        visited_at=first_published_at,
        published_to_owner_at=first_published_at,
        owner_summary="Résumé initial publié au propriétaire.",
    )
    visit.refresh_from_db()

    # 1. Modifications silencieuses strictement interdites sur une visite VALIDATED_SHARED
    with pytest.raises(ValidationError):
        update_visit_content(
            actor=env["steward_lead_a"],
            visit=visit,
            owner_summary="Modification silencieuse interdite",
        )
    with pytest.raises(ValidationError):
        create_observation(
            actor=env["steward_lead_a"],
            prop=env["prop_a"],
            visit=visit,
            inspection_point=env["point_c15"],
            severity=ObservationSeverity.INDICE,
        )
    with pytest.raises(ValidationError):
        update_observation(
            actor=env["steward_lead_a"],
            observation=obs,
            note="Modification silencieuse d'observation publiée",
        )

    # 2. Réouverture pour correction : interdite sans motif ou par STEWARD_SUPPORT
    with pytest.raises(PermissionDenied):
        reopen_visit_for_correction(
            actor=env["steward_support_a"], visit=visit, reason="Correction typo"
        )
    with pytest.raises(ValidationError):
        reopen_visit_for_correction(actor=env["steward_lead_a"], visit=visit, reason="   ")

    # 3. Réouverture autorisée et tracée (VALIDATED_SHARED -> TO_REVIEW)
    visit = reopen_visit_for_correction(
        actor=env["steward_lead_a"],
        visit=visit,
        reason="Correction de la recommandation saisonnière suite au retour propriétaire.",
    )
    visit.refresh_from_db()
    assert visit.status == VisitStatus.TO_REVIEW
    assert visit.revision == 2

    # Pendant TO_REVIEW, la correction contrôlée est autorisée
    visit = update_visit_content(
        actor=env["steward_lead_a"],
        visit=visit,
        owner_summary="Résumé corrigé après réouverture officielle.",
    )
    obs = update_observation(
        actor=env["steward_lead_a"],
        observation=obs,
        note="Constat précisé lors de la révision.",
    )

    # 4. Revalidation obligatoire (TO_REVIEW -> VALIDATED_SHARED)
    visit = validate_and_publish_visit(
        actor=env["steward_lead_a"], visit=visit, reason="Revalidation après correction."
    )
    visit.refresh_from_db()
    assert visit.status == VisitStatus.VALIDATED_SHARED
    assert visit.published_to_owner_at == first_published_at
    assert visit.owner_summary == "Résumé corrigé après réouverture officielle."

    # 5. Traçabilité historique : la réouverture conserve motif + résumé précédent + revalidation
    history = get_visit_transition_history(visit)
    assert len(history) == 2
    assert history[0]["from_status"] == VisitStatus.VALIDATED_SHARED
    assert history[0]["to_status"] == VisitStatus.TO_REVIEW
    assert "recommandation saisonnière" in history[0]["reason"]
    assert history[0]["metadata"]["previous_owner_summary"] == "Résumé initial publié au propriétaire."
    assert history[1]["from_status"] == VisitStatus.TO_REVIEW
    assert history[1]["to_status"] == VisitStatus.VALIDATED_SHARED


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

    # Une visite archivée est strictement verrouillée en écriture
    with pytest.raises(ValidationError):
        update_visit_content(actor=env["steward_lead_a"], visit=archived_pub, owner_summary="Modif archive")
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
    La validation/publication d'une visite ne diffuse jamais Visit.internal_notes,
    Observation.internal_note, ni les observations INTERNAL_ONLY.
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
    # L'observation INTERNAL_ONLY n'est jamais promue en OWNER_VISIBLE lors de la validation
    assert internal_obs.visibility == VisibilityLevel.INTERNAL_ONLY

    # Projection propriétaire : zéro fuite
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

    # L'historique de transition ne contient aucune fuite de notes internes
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
