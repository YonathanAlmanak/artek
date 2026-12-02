"""Tests TDD comportementaux — Sous-cycle 3.2A : Visit & Observation (données isolées)."""

import uuid

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, connection, transaction
from django.db.models.deletion import ProtectedError
from django.utils import timezone

from apps.accounts.models import PropertyMembership, User
from apps.accounts.services import seed_default_roles
from apps.core.models import GlobalRole, RoleCode, VisibilityLevel
from apps.inspections.models import (
    InspectionPoint,
    InspectionPointSection,
    InspectionTemplate,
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
    create_observation,
    create_visit,
    seed_artec_standard_template,
    start_visit,
    submit_visit_for_review,
    validate_and_publish_visit,
)
from apps.properties.models import (
    Building,
    BuildingType,
    Component,
    ComponentCategory,
    Equipment,
    EquipmentCategory,
    Property,
    Space,
    SpaceType,
)


@pytest.fixture
def isolated_32a_env(db):
    """Jeu de données 100 % isolé (sans toucher au dossier pilote)."""
    roles = seed_default_roles()
    template_v1 = seed_artec_standard_template()

    template_v2 = InspectionTemplate.objects.create(
        code="ARTEFACT_STANDARD",
        name="Grille Artefact Standard v2",
        version=2,
        is_default=False,
        is_active=True,
    )
    point_v2_c01 = InspectionPoint.objects.create(
        template=template_v2,
        code="C01",
        section=InspectionPointSection.CORE,
        title="Façades (version 2)",
        sort_order=1,
    )

    steward_a = User.objects.create_user(
        email="steward.a.32a@test.local",
        first_name="Steward",
        last_name="Alpha",
        global_role=GlobalRole.STEWARD,
    )
    steward_b = User.objects.create_user(
        email="steward.b.32a@test.local",
        first_name="Steward",
        last_name="Beta",
        global_role=GlobalRole.STEWARD,
    )
    owner_a = User.objects.create_user(
        email="owner.a.32a@test.local",
        first_name="Owner",
        last_name="Alpha",
        global_role=GlobalRole.OWNER,
    )
    occupant_a = User.objects.create_user(
        email="occupant.a.32a@test.local",
        first_name="Occupant",
        last_name="Alpha",
        global_role=GlobalRole.OWNER,
    )
    contractor_a = User.objects.create_user(
        email="contractor.a.32a@test.local",
        first_name="Contractor",
        last_name="Alpha",
        global_role=GlobalRole.CONTRACTOR,
    )
    owner_b = User.objects.create_user(
        email="owner.b.32a@test.local",
        first_name="Owner",
        last_name="Beta",
        global_role=GlobalRole.OWNER,
    )

    prop_a = Property.objects.create(
        reference_code="P-TEST-32A-ALPHA",
        name="Chalet Alpha Test",
        address_line1="100 chemin Alpha",
        municipality="Rawdon",
    )
    prop_b = Property.objects.create(
        reference_code="P-TEST-32A-BETA",
        name="Chalet Beta Test",
        address_line1="200 chemin Beta",
        municipality="Sutton",
    )

    PropertyMembership.objects.create(user=steward_a, property=prop_a, role=roles[RoleCode.STEWARD_LEAD])
    PropertyMembership.objects.create(user=owner_a, property=prop_a, role=roles[RoleCode.OWNER])
    PropertyMembership.objects.create(
        user=occupant_a, property=prop_a, role=roles[RoleCode.OCCUPANT_READONLY]
    )
    PropertyMembership.objects.create(
        user=contractor_a, property=prop_a, role=roles[RoleCode.CONTRACTOR]
    )
    PropertyMembership.objects.create(user=steward_b, property=prop_b, role=roles[RoleCode.STEWARD_LEAD])
    PropertyMembership.objects.create(user=owner_b, property=prop_b, role=roles[RoleCode.OWNER])

    building_a = Building.objects.create(
        property=prop_a, name="Maison Alpha", building_type=BuildingType.MAIN_HOUSE
    )
    space_a = Space.objects.create(
        property=prop_a, building=building_a, name="Salle mécanique Alpha", space_type=SpaceType.UTILITY_ROOM
    )
    component_a = Component.objects.create(
        property=prop_a, building=building_a, category=ComponentCategory.ROOFING, name="Toiture Alpha"
    )
    equipment_a = Equipment.objects.create(
        property=prop_a,
        building=building_a,
        space=space_a,
        category=EquipmentCategory.WATER_HEATER,
        name="Chauffe-eau Alpha",
    )

    building_b = Building.objects.create(
        property=prop_b, name="Maison Beta", building_type=BuildingType.MAIN_HOUSE
    )
    space_b = Space.objects.create(
        property=prop_b, building=building_b, name="Sous-sol Beta", space_type=SpaceType.BASEMENT
    )
    component_b = Component.objects.create(
        property=prop_b, building=building_b, category=ComponentCategory.FOUNDATION, name="Fondation Beta"
    )
    equipment_b = Equipment.objects.create(
        property=prop_b,
        building=building_b,
        space=space_b,
        category=EquipmentCategory.SUMP_PUMP,
        name="Pompe Beta",
    )

    point_v1_c07 = template_v1.points.get(code="C07")
    point_v1_c15 = template_v1.points.get(code="C15")

    return {
        "template_v1": template_v1,
        "template_v2": template_v2,
        "point_v1_c07": point_v1_c07,
        "point_v1_c15": point_v1_c15,
        "point_v2_c01": point_v2_c01,
        "steward_a": steward_a,
        "steward_b": steward_b,
        "owner_a": owner_a,
        "occupant_a": occupant_a,
        "contractor_a": contractor_a,
        "owner_b": owner_b,
        "prop_a": prop_a,
        "prop_b": prop_b,
        "building_a": building_a,
        "space_a": space_a,
        "component_a": component_a,
        "equipment_a": equipment_a,
        "building_b": building_b,
        "space_b": space_b,
        "component_b": component_b,
        "equipment_b": equipment_b,
    }


@pytest.mark.django_db
def test_grid_observation_auto_fills_and_freezes_title_and_distinguishes_not_inspected_from_ras(
    isolated_32a_env,
):
    env = isolated_32a_env
    visit = Visit.objects.create(
        visit_code="V-0001",
        property=env["prop_a"],
        template=env["template_v1"],
        inspector=env["steward_a"],
        visit_type=VisitType.BSI,
    )

    obs_not_inspected = Observation.objects.create(
        property=env["prop_a"],
        visit=visit,
        inspection_point=env["point_v1_c07"],
        author=env["steward_a"],
    )
    obs_ras = Observation.objects.create(
        property=env["prop_a"],
        visit=visit,
        inspection_point=env["point_v1_c15"],
        severity=ObservationSeverity.RAS,
        author=env["steward_a"],
    )

    # Distinction explicite NOT_INSPECTED vs RAS
    assert obs_not_inspected.severity == ObservationSeverity.NOT_INSPECTED
    assert obs_ras.severity == ObservationSeverity.RAS
    assert obs_not_inspected.severity != obs_ras.severity

    # Titre auto-rempli depuis le point de grille à la création
    assert obs_not_inspected.title == "Revêtement de toit"
    assert obs_ras.title == "Chauffe-eau"

    # Le titre reste figé même si le libellé du point de grille évolue par la suite
    point = env["point_v1_c07"]
    point.title = "Toiture (libellé renommé ultérieurement)"
    point.save(update_fields=["title"])

    obs_not_inspected.refresh_from_db()
    assert obs_not_inspected.title == "Revêtement de toit"


@pytest.mark.django_db
def test_adhoc_observation_forbids_not_inspected_and_requires_concrete_target(isolated_32a_env):
    env = isolated_32a_env

    # 1. Une observation ponctuelle (sans inspection_point) NE PEUT PAS être NOT_INSPECTED
    with pytest.raises((ValidationError, IntegrityError)), transaction.atomic():
        Observation.objects.create(
            property=env["prop_a"],
            equipment=env["equipment_a"],
            severity=ObservationSeverity.NOT_INSPECTED,
            title="Constat ponctuel invalide",
            author=env["steward_a"],
        )

    # 2. Une observation ponctuelle sans point de grille ni composante/équipement/espace est rejetée
    with pytest.raises((ValidationError, IntegrityError)), transaction.atomic():
        Observation.objects.create(
            property=env["prop_a"],
            severity=ObservationSeverity.DEFECT,
            title="Observation flottante sans cible",
            author=env["steward_a"],
        )

    # 3. Une observation ponctuelle ciblée avec un constat réel (ex. INDICE) est acceptée
    valid_adhoc = Observation.objects.create(
        property=env["prop_a"],
        equipment=env["equipment_a"],
        severity=ObservationSeverity.INDICE,
        title="Léger suintement soupape",
        note="Trace humide au bas de la soupape de décharge.",
        author=env["steward_a"],
    )
    assert valid_adhoc.inspection_point is None
    assert valid_adhoc.severity == ObservationSeverity.INDICE

    # 4. Contournement ORM (QuerySet.update) bloqué au niveau PostgreSQL par CheckConstraint
    with pytest.raises(IntegrityError), transaction.atomic():
        Observation.objects.filter(pk=valid_adhoc.pk).update(
            severity=ObservationSeverity.NOT_INSPECTED
        )


@pytest.mark.django_db
def test_observation_enforces_cross_property_and_template_version_integrity(isolated_32a_env):
    env = isolated_32a_env
    visit_a = Visit.objects.create(
        visit_code="V-0001",
        property=env["prop_a"],
        template=env["template_v1"],
        inspector=env["steward_a"],
    )
    visit_b = Visit.objects.create(
        visit_code="V-0001",
        property=env["prop_b"],
        template=env["template_v1"],
        inspector=env["steward_b"],
    )

    # 1. Observation sur prop_a liée à une visite de prop_b -> rejetée
    with pytest.raises(ValidationError):
        Observation.objects.create(
            property=env["prop_a"],
            visit=visit_b,
            inspection_point=env["point_v1_c07"],
            author=env["steward_a"],
        )

    # 2. Observation sur visite v1 liée à un InspectionPoint de v2 -> rejetée
    with pytest.raises(ValidationError):
        Observation.objects.create(
            property=env["prop_a"],
            visit=visit_a,
            inspection_point=env["point_v2_c01"],
            author=env["steward_a"],
        )

    # 3. Observation sur prop_a liée à un component, equipment ou space de prop_b -> rejetée
    with pytest.raises(ValidationError):
        Observation.objects.create(
            property=env["prop_a"],
            component=env["component_b"],
            severity=ObservationSeverity.DEFECT,
            author=env["steward_a"],
        )
    with pytest.raises(ValidationError):
        Observation.objects.create(
            property=env["prop_a"],
            equipment=env["equipment_b"],
            severity=ObservationSeverity.DEFECT,
            author=env["steward_a"],
        )
    with pytest.raises(ValidationError):
        Observation.objects.create(
            property=env["prop_a"],
            space=env["space_b"],
            severity=ObservationSeverity.DEFECT,
            author=env["steward_a"],
        )


@pytest.mark.django_db
def test_postgres_constraints_enforce_uniqueness_client_sync_id_revision_and_publication(
    isolated_32a_env,
):
    env = isolated_32a_env
    sync_uuid_visit = uuid.uuid4()
    sync_uuid_obs = uuid.uuid4()

    visit_1 = Visit.objects.create(
        visit_code="V-0101",
        property=env["prop_a"],
        template=env["template_v1"],
        inspector=env["steward_a"],
        client_sync_id=sync_uuid_visit,
    )

    # 1. Doublon (property, visit_code) bloqué par PostgreSQL
    with pytest.raises(IntegrityError), transaction.atomic():
        Visit.objects.create(
            visit_code="V-0101",
            property=env["prop_a"],
            template=env["template_v1"],
            inspector=env["steward_a"],
        )

    # 2. Unicité partielle globale de Visit.client_sync_id (même sur une autre propriété)
    with pytest.raises(IntegrityError), transaction.atomic():
        Visit.objects.create(
            visit_code="V-0999",
            property=env["prop_b"],
            template=env["template_v1"],
            inspector=env["steward_b"],
            client_sync_id=sync_uuid_visit,
        )

    # 3. Plusieurs visites sans client_sync_id (NULL) restent autorisées
    visit_2 = Visit.objects.create(
        visit_code="V-0102",
        property=env["prop_a"],
        template=env["template_v1"],
        inspector=env["steward_a"],
        client_sync_id=None,
    )
    assert visit_2.client_sync_id is None

    # 4. Doublon ligne de grille (visit, inspection_point) sans component/equipment -> bloqué
    Observation.objects.create(
        property=env["prop_a"],
        visit=visit_1,
        inspection_point=env["point_v1_c07"],
        severity=ObservationSeverity.RAS,
        author=env["steward_a"],
        client_sync_id=sync_uuid_obs,
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        Observation.objects.create(
            property=env["prop_a"],
            visit=visit_1,
            inspection_point=env["point_v1_c07"],
            severity=ObservationSeverity.INDICE,
            author=env["steward_a"],
        )

    # 5. Unicité partielle globale de Observation.client_sync_id
    with pytest.raises(IntegrityError), transaction.atomic():
        Observation.objects.create(
            property=env["prop_a"],
            visit=visit_2,
            inspection_point=env["point_v1_c07"],
            severity=ObservationSeverity.RAS,
            author=env["steward_a"],
            client_sync_id=sync_uuid_obs,
        )

    # 6. revision >= 1 imposé en PostgreSQL
    with pytest.raises(IntegrityError), transaction.atomic():
        Visit.objects.create(
            visit_code="V-BAD-REV",
            property=env["prop_a"],
            template=env["template_v1"],
            inspector=env["steward_a"],
            revision=0,
        )

    # 7. VALIDATED_SHARED requiert published_to_owner_at non NULL en PostgreSQL
    with pytest.raises(IntegrityError), transaction.atomic():
        Visit.objects.create(
            visit_code="V-BAD-PUB",
            property=env["prop_a"],
            template=env["template_v1"],
            inspector=env["steward_a"],
            status=VisitStatus.VALIDATED_SHARED,
            published_to_owner_at=None,
        )


@pytest.mark.django_db
def test_protect_preserves_visit_and_observation_history_across_multiple_visits(isolated_32a_env):
    env = isolated_32a_env
    visit_1 = Visit.objects.create(
        visit_code="V-0001",
        property=env["prop_a"],
        template=env["template_v1"],
        inspector=env["steward_a"],
    )
    obs_1 = Observation.objects.create(
        property=env["prop_a"],
        visit=visit_1,
        inspection_point=env["point_v1_c07"],
        severity=ObservationSeverity.INDICE,
        note="Bardeau légèrement soulevé en 2026",
        author=env["steward_a"],
    )
    visit_2 = Visit.objects.create(
        visit_code="V-0002",
        property=env["prop_a"],
        template=env["template_v1"],
        inspector=env["steward_a"],
    )
    Observation.objects.create(
        property=env["prop_a"],
        visit=visit_2,
        inspection_point=env["point_v1_c07"],
        severity=ObservationSeverity.RAS,
        note="Réparé et sain en 2027",
        author=env["steward_a"],
    )

    # La 2e visite n'écrase pas la 1re
    obs_1.refresh_from_db()
    assert obs_1.severity == ObservationSeverity.INDICE
    assert Observation.objects.filter(property=env["prop_a"], inspection_point=env["point_v1_c07"]).count() == 2

    # PROTECT empêche toute suppression en cascade
    with pytest.raises(ProtectedError):
        visit_1.delete()
    with pytest.raises(ProtectedError):
        env["point_v1_c07"].delete()
    with pytest.raises(ProtectedError):
        env["template_v1"].delete()
    with pytest.raises(ProtectedError):
        env["prop_a"].delete()


@pytest.mark.django_db
def test_archived_unpublished_visit_never_visible_to_owner_while_published_archived_remains_visible(
    isolated_32a_env,
):
    env = isolated_32a_env
    now = timezone.now()

    draft_visit = Visit.objects.create(
        visit_code="V-DRAFT",
        property=env["prop_a"],
        template=env["template_v1"],
        inspector=env["steward_a"],
        status=VisitStatus.TO_REVIEW,
        published_to_owner_at=None,
    )
    archived_unpublished = Visit.objects.create(
        visit_code="V-ARCH-UNPUB",
        property=env["prop_a"],
        template=env["template_v1"],
        inspector=env["steward_a"],
        status=VisitStatus.ARCHIVED,
        published_to_owner_at=None,
    )
    validated_visit = Visit.objects.create(
        visit_code="V-VALID",
        property=env["prop_a"],
        template=env["template_v1"],
        inspector=env["steward_a"],
        status=VisitStatus.VALIDATED_SHARED,
        published_to_owner_at=now,
    )
    archived_after_publish = Visit.objects.create(
        visit_code="V-ARCH-PUB",
        property=env["prop_a"],
        template=env["template_v1"],
        inspector=env["steward_a"],
        status=VisitStatus.ARCHIVED,
        published_to_owner_at=now,
    )

    # Propriétaire : voit UNIQUEMENT les visites publiées (VALIDATED_SHARED ou ARCHIVED avec published_to_owner_at)
    owner_visit_ids = set(
        visit_queryset_for_user(env["owner_a"], env["prop_a"]).values_list("id", flat=True)
    )
    assert owner_visit_ids == {validated_visit.id, archived_after_publish.id}
    assert draft_visit.id not in owner_visit_ids
    assert archived_unpublished.id not in owner_visit_ids

    # Accès direct refusé sur brouillon et archivée non publiée
    with pytest.raises(PermissionDenied):
        get_authorized_visit_or_403(env["owner_a"], draft_visit.id)
    with pytest.raises(PermissionDenied):
        get_authorized_visit_or_403(env["owner_a"], archived_unpublished.id)

    # Autre propriétaire (prop_b) et fournisseur (prop_a) : refusés partout
    with pytest.raises(PermissionDenied):
        get_authorized_visit_or_403(env["owner_b"], validated_visit.id)
    assert not visit_queryset_for_user(env["contractor_a"], env["prop_a"]).exists()
    with pytest.raises(PermissionDenied):
        get_authorized_visit_or_403(env["contractor_a"], validated_visit.id)

    # Intendant habilité sur prop_a : voit les 4 visites
    steward_visit_ids = set(
        visit_queryset_for_user(env["steward_a"], env["prop_a"]).values_list("id", flat=True)
    )
    assert steward_visit_ids == {
        draft_visit.id,
        archived_unpublished.id,
        validated_visit.id,
        archived_after_publish.id,
    }


@pytest.mark.django_db
def test_internal_notes_strictly_excluded_from_projections_and_blocked_on_direct_access(
    isolated_32a_env,
):
    env = isolated_32a_env
    # Préparation conforme au verrou Option B : création des observations avant validation de la visite
    visit = Visit.objects.create(
        visit_code="V-PUB-01",
        property=env["prop_a"],
        template=env["template_v1"],
        inspector=env["steward_a"],
        status=VisitStatus.TO_REVIEW,
        visited_at=timezone.now(),
        positive_highlights="Toiture saine et vide sanitaire sec.",
        owner_summary="Bilan global très positif.",
        internal_notes="SECRET VISITE ARTEFACT — NE JAMAIS DIFFUSER",
    )
    shared_obs = Observation.objects.create(
        property=env["prop_a"],
        visit=visit,
        inspection_point=env["point_v1_c07"],
        severity=ObservationSeverity.INDICE,
        note="Solins à surveiller au printemps.",
        recommendation="Vérifier calfeutrage en mai.",
        internal_note="SECRET OBSERVATION ARTEFACT — STRICTEMENT INTERNE",
        visibility=VisibilityLevel.OWNER_VISIBLE,
        author=env["steward_a"],
    )
    internal_only_obs = Observation.objects.create(
        property=env["prop_a"],
        visit=visit,
        inspection_point=env["point_v1_c15"],
        severity=ObservationSeverity.INDICE,
        note="Constat interne uniquement.",
        internal_note="SECRET CONSTAT INTERNAL_ONLY",
        visibility=VisibilityLevel.INTERNAL_ONLY,
        author=env["steward_a"],
    )
    visit = validate_and_publish_visit(actor=env["steward_a"], visit=visit)

    # 1. Projection Propriétaire : aucune clé ni valeur de notes internes
    owner_visit_payload = serialize_visit_for_user(env["owner_a"], visit)
    assert "internal_notes" not in owner_visit_payload
    assert "SECRET VISITE ARTEFACT" not in str(owner_visit_payload)
    assert owner_visit_payload["owner_summary"] == "Bilan global très positif."

    owner_obs_payload = serialize_observation_for_user(env["owner_a"], shared_obs)
    assert "internal_note" not in owner_obs_payload
    assert "SECRET OBSERVATION ARTEFACT" not in str(owner_obs_payload)
    assert owner_obs_payload["note"] == "Solins à surveiller au printemps."

    # 2. Observation INTERNAL_ONLY invisible au propriétaire (QuerySet ET accès direct)
    owner_obs_ids = set(
        observation_queryset_for_user(env["owner_a"], visit).values_list("id", flat=True)
    )
    assert owner_obs_ids == {shared_obs.id}
    with pytest.raises(PermissionDenied):
        get_authorized_observation_or_403(env["owner_a"], internal_only_obs.id)

    # 3. Accès directs aux notes internes bloqués pour Propriétaire, Occupant, Fournisseur et autre Intendant
    for forbidden_user in (
        env["owner_a"],
        env["occupant_a"],
        env["contractor_a"],
        env["steward_b"],
    ):
        with pytest.raises(PermissionDenied):
            get_visit_internal_notes_for_user(forbidden_user, visit)
        with pytest.raises(PermissionDenied):
            get_observation_internal_note_for_user(forbidden_user, shared_obs)

    # 4. Fournisseur bloqué sur les projections visite et observation de visite
    with pytest.raises(PermissionDenied):
        serialize_visit_for_user(env["contractor_a"], visit)
    with pytest.raises(PermissionDenied):
        serialize_observation_for_user(env["contractor_a"], shared_obs)

    # 5. Intendant habilité sur prop_a : accès légitime complet
    steward_visit_payload = serialize_visit_for_user(env["steward_a"], visit)
    assert steward_visit_payload["internal_notes"] == "SECRET VISITE ARTEFACT — NE JAMAIS DIFFUSER"
    assert (
        get_visit_internal_notes_for_user(env["steward_a"], visit)
        == "SECRET VISITE ARTEFACT — NE JAMAIS DIFFUSER"
    )
    assert (
        get_observation_internal_note_for_user(env["steward_a"], shared_obs)
        == "SECRET OBSERVATION ARTEFACT — STRICTEMENT INTERNE"
    )


@pytest.mark.django_db
def test_observation_title_autofill_never_overwrites_existing_custom_title(isolated_32a_env):
    env = isolated_32a_env
    visit = create_visit(
        actor=env["steward_a"],
        prop=env["prop_a"],
        visit_code="V-TITLE-01",
        template=env["template_v1"],
    )

    # 1. Un titre personnalisé fourni à la création n'est JAMAIS écrasé par inspection_point.title
    custom_obs = create_observation(
        actor=env["steward_a"],
        prop=env["prop_a"],
        visit=visit,
        inspection_point=env["point_v1_c07"],
        severity=ObservationSeverity.INDICE,
        title="Toiture versant Nord — bardeaux 2012",
    )
    assert custom_obs.title == "Toiture versant Nord — bardeaux 2012"

    # 2. Une mise à jour ultérieure ne réécrit pas non plus un titre déjà figé
    custom_obs.note = "Complément d'observation."
    custom_obs.save()
    custom_obs.refresh_from_db()
    assert custom_obs.title == "Toiture versant Nord — bardeaux 2012"


@pytest.mark.django_db
def test_protect_django_vs_postgres_foreign_key_deletion_behavior(isolated_32a_env):
    """
    Vérifie distinctement :
    1. Django ORM (on_delete=PROTECT) : bloque immédiatement en Python (ProtectedError).
    2. PostgreSQL (FK DEFERRABLE INITIALLY DEFERRED générée par Django) : un DELETE SQL brut
       n'échoue pas à l'instruction même, mais échoue avec ForeignKeyViolation (IntegrityError)
       au moment de la vérification des contraintes (SET CONSTRAINTS ALL IMMEDIATE / COMMIT).
    """
    env = isolated_32a_env
    visit = create_visit(
        actor=env["steward_a"],
        prop=env["prop_a"],
        visit_code="V-FK-01",
        template=env["template_v1"],
    )
    create_observation(
        actor=env["steward_a"],
        prop=env["prop_a"],
        visit=visit,
        inspection_point=env["point_v1_c07"],
        severity=ObservationSeverity.RAS,
    )

    # Niveau 1 (Django ORM) : ProtectedError immédiat avant tout DELETE SQL
    with pytest.raises(ProtectedError):
        visit.delete()

    # Niveau 2 (PostgreSQL brut) : FK différée bloquée à la vérification / COMMIT (savepoint annulé)
    with pytest.raises(IntegrityError), transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM inspections_visit WHERE id = %s", [str(visit.id)])
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")

    # Après rollback du savepoint, la visite est toujours intacte
    assert Visit.objects.filter(pk=visit.pk).exists()


@pytest.mark.django_db
def test_services_enforce_conduct_visit_rbac_and_projection_flags_uninspected_points(
    isolated_32a_env,
):
    env = isolated_32a_env
    visit = create_visit(
        actor=env["steward_a"],
        prop=env["prop_a"],
        visit_code="V-SVC-01",
        template=env["template_v1"],
    )

    # OWNER, OCCUPANT, CONTRACTOR et intendant d'une autre propriété ne peuvent créer ni visite ni observation
    for forbidden in (env["owner_a"], env["occupant_a"], env["contractor_a"], env["steward_b"]):
        with pytest.raises(PermissionDenied):
            create_visit(
                actor=forbidden,
                prop=env["prop_a"],
                visit_code="V-FORBIDDEN",
                template=env["template_v1"],
            )
        with pytest.raises(PermissionDenied):
            create_observation(
                actor=forbidden,
                prop=env["prop_a"],
                visit=visit,
                inspection_point=env["point_v1_c07"],
                severity=ObservationSeverity.RAS,
            )

    # 1 point RAS + 1 point NOT_INSPECTED -> la projection partagée signale explicitement la non-exhaustivité
    visit = start_visit(actor=env["steward_a"], visit=visit)
    create_observation(
        actor=env["steward_a"],
        prop=env["prop_a"],
        visit=visit,
        inspection_point=env["point_v1_c15"],
        severity=ObservationSeverity.RAS,
    )
    create_observation(
        actor=env["steward_a"],
        prop=env["prop_a"],
        visit=visit,
        inspection_point=env["point_v1_c07"],
        severity=ObservationSeverity.NOT_INSPECTED,
        note="Toiture entièrement couverte de neige.",
    )
    visit = submit_visit_for_review(actor=env["steward_a"], visit=visit)
    visit = validate_and_publish_visit(actor=env["steward_a"], visit=visit)

    owner_payload = serialize_visit_for_user(env["owner_a"], visit)
    assert owner_payload["has_uninspected_points"] is True
    assert owner_payload["uninspected_points_count"] == 1
    assert "internal_notes" not in owner_payload
