"""Tests TDD comportementaux — Cycle 3.3C, Tranche 2 : Saisie mobile-first des observations BSI."""

from datetime import timedelta

import pytest
from django.test import Client
from django.utils import timezone

from apps.accounts.models import PropertyMembership, User
from apps.accounts.services import seed_default_roles
from apps.core.models import GlobalRole, RoleCode, VisibilityLevel
from apps.inspections.models import (
    InspectionPoint,
    Observation,
    ObservationSeverity,
    VisitType,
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
    PropertyStatus,
    Space,
    SpaceType,
)
from apps.timeline.models import ActivityEventType, ActivityLog


@pytest.fixture
def env_33c_t2(db):
    """Environnement isolé Tranche 2 (2 propriétés, bâtiments/espaces/équipements, 5 rôles)."""
    roles = seed_default_roles()
    template = seed_artec_standard_template()

    steward_lead_a = User.objects.create_user(
        email="lead.a.t2@test.local",
        password="PasswordT2!Strong",
        first_name="Yonathan",
        last_name="Intendant",
        global_role=GlobalRole.STEWARD,
    )
    steward_support_a = User.objects.create_user(
        email="support.a.t2@test.local",
        password="PasswordT2!Strong",
        first_name="Alex",
        last_name="Support",
        global_role=GlobalRole.STEWARD,
    )
    owner_a = User.objects.create_user(
        email="owner.a.t2@test.local",
        password="PasswordT2!Strong",
        first_name="Camille",
        last_name="Proprietaire",
        global_role=GlobalRole.OWNER,
    )
    occupant_a = User.objects.create_user(
        email="occupant.a.t2@test.local",
        password="PasswordT2!Strong",
        first_name="Marc",
        last_name="Occupant",
        global_role=GlobalRole.OWNER,
    )
    contractor_a = User.objects.create_user(
        email="contractor.a.t2@test.local",
        password="PasswordT2!Strong",
        first_name="Luc",
        last_name="Fournisseur",
        global_role=GlobalRole.CONTRACTOR,
    )
    steward_lead_b = User.objects.create_user(
        email="lead.b.t2@test.local",
        password="PasswordT2!Strong",
        first_name="Sophie",
        last_name="Beta",
        global_role=GlobalRole.STEWARD,
    )

    prop_a = Property.objects.create(
        reference_code="P-T2-ALPHA",
        name="Chalet Alpha T2",
        municipality="Rawdon",
        address_line1="10 chemin des Pins",
        status=PropertyStatus.ONBOARDING,
        active_feature_codes=["D01"],
    )
    prop_b = Property.objects.create(
        reference_code="P-T2-BETA",
        name="Maison Beta T2",
        municipality="Sutton",
        address_line1="25 rue Principale",
        status=PropertyStatus.ACTIVE,
        active_feature_codes=["D01"],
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
        property=prop_a, name="Chalet principal", building_type=BuildingType.MAIN_HOUSE
    )
    space_a = Space.objects.create(
        property=prop_a,
        building=building_a,
        name="Salle mécanique",
        space_type=SpaceType.UTILITY_ROOM,
    )
    component_a = Component.objects.create(
        property=prop_a,
        building=building_a,
        space=space_a,
        category=ComponentCategory.ROOFING,
        name="Toiture tôle",
    )
    equipment_a = Equipment.objects.create(
        property=prop_a,
        building=building_a,
        space=space_a,
        category=EquipmentCategory.WATER_HEATER,
        name="Chauffe-eau Giant 60g",
    )

    building_b = Building.objects.create(
        property=prop_b, name="Maison Beta", building_type=BuildingType.MAIN_HOUSE
    )
    equipment_b = Equipment.objects.create(
        property=prop_b,
        building=building_b,
        category=EquipmentCategory.WATER_HEATER,
        name="Chauffe-eau Beta",
    )

    visit_a = create_visit(
        actor=steward_lead_a,
        prop=prop_a,
        visit_code="V-T2-001",
        template=template,
        visit_type=VisitType.BSI,
    )
    visit_a = start_visit(actor=steward_lead_a, visit=visit_a)

    def _client_for(user: User | None) -> Client:
        c = Client()
        if user is not None:
            c.force_login(user)
        return c

    return {
        "template": template,
        "prop_a": prop_a,
        "prop_b": prop_b,
        "building_a": building_a,
        "space_a": space_a,
        "component_a": component_a,
        "equipment_a": equipment_a,
        "equipment_b": equipment_b,
        "visit_a": visit_a,
        "steward_lead_a": steward_lead_a,
        "steward_support_a": steward_support_a,
        "owner_a": owner_a,
        "occupant_a": occupant_a,
        "contractor_a": contractor_a,
        "steward_lead_b": steward_lead_b,
        "client_for": _client_for,
    }


@pytest.mark.django_db
def test_point_detail_context_and_one_tap_grid_observation_create_update(env_33c_t2):
    """
    - Ouverture mobile d'un point d'inspection (/visits/<id>/points/C01/) avec contexte permanent
      (propriété, visite, bâtiment/espace, section, progression, point suivant C02).
    - Qualification 1-tap + documentation client vs note interne confidentielle -> crée Observation
      avec ActivityLog INTERNAL_ONLY et mise à jour OOB de la barre de progression.
    - Modification ultérieure avec expected_revision -> incrémente revision et journalise OBSERVATION_UPDATED.
    - Changement de sévérité 1-tap rapide (quick_mode=1) préserve les notes déjà saisies.
    """
    client = env_33c_t2["client_for"](env_33c_t2["steward_lead_a"])
    visit = env_33c_t2["visit_a"]
    space = env_33c_t2["space_a"]

    point_resp = client.get(f"/visits/{visit.id}/points/C01/")
    assert point_resp.status_code == 200
    html = point_resp.content.decode("utf-8")
    assert "Chalet Alpha T2" in html
    assert "V-T2-001" in html
    assert "C01" in html
    assert "C02" in html
    assert "Salle mécanique" in html
    for label in ("RAS", "Indice", "Défectuosité", "Sécurité", "Non inspecté"):
        assert label in html

    # Création initiale
    create_resp = client.post(
        f"/visits/{visit.id}/points/C01/save/",
        data={
            "severity": ObservationSeverity.INDICE,
            "space": str(space.id),
            "note": "Calfeutrage de fenêtre nord légèrement fissuré.",
            "recommendation": "Prévoir réfection au printemps.",
            "internal_note": "CONFIDENTIEL-C01-SURVEILLER",
            "visibility": VisibilityLevel.OWNER_VISIBLE,
        },
    )
    assert create_resp.status_code == 200
    create_html = create_resp.content.decode("utf-8")
    assert "Enregistré" in create_html
    assert 'id="visit-progress-bar"' in create_html
    assert 'hx-swap-oob="true"' in create_html

    obs = Observation.objects.get(visit=visit, inspection_point__code="C01")
    assert obs.severity == ObservationSeverity.INDICE
    assert obs.space_id == space.id
    assert obs.note == "Calfeutrage de fenêtre nord légèrement fissuré."
    assert obs.recommendation == "Prévoir réfection au printemps."
    assert obs.internal_note == "CONFIDENTIEL-C01-SURVEILLER"
    assert obs.revision == 1
    assert ActivityLog.objects.filter(
        property=env_33c_t2["prop_a"],
        event_type=ActivityEventType.OBSERVATION_RECORDED,
        target_object_id=obs.id,
        visibility=VisibilityLevel.INTERNAL_ONLY,
    ).exists()

    # Modification complète avec expected_revision=1
    update_resp = client.post(
        f"/visits/{visit.id}/points/C01/save/",
        data={
            "expected_revision": "1",
            "severity": ObservationSeverity.DEFECT,
            "space": str(space.id),
            "note": "Calfeutrage décollé laissant entrer l'air froid.",
            "recommendation": "Remplacer le joint avant l'hiver.",
            "internal_note": "CONFIDENTIEL-C01-MAJ",
            "visibility": VisibilityLevel.OWNER_VISIBLE,
        },
    )
    assert update_resp.status_code == 200
    obs.refresh_from_db()
    assert obs.severity == ObservationSeverity.DEFECT
    assert obs.revision == 2
    assert obs.internal_note == "CONFIDENTIEL-C01-MAJ"
    assert ActivityLog.objects.filter(
        property=env_33c_t2["prop_a"],
        event_type=ActivityEventType.OBSERVATION_UPDATED,
        target_object_id=obs.id,
    ).exists()

    # Qualification 1-tap rapide depuis la grille (quick_mode=1) : ne détruit pas note/internal_note !
    quick_resp = client.post(
        f"/visits/{visit.id}/points/C01/save/",
        data={
            "quick_mode": "1",
            "expected_revision": "2",
            "severity": ObservationSeverity.SAFETY,
        },
    )
    assert quick_resp.status_code == 200
    obs.refresh_from_db()
    assert obs.severity == ObservationSeverity.SAFETY
    assert obs.revision == 3
    assert obs.note == "Calfeutrage décollé laissant entrer l'air froid."
    assert obs.internal_note == "CONFIDENTIEL-C01-MAJ"


@pytest.mark.django_db
def test_double_submission_idempotence_and_revision_conflict_409(env_33c_t2):
    """
    - Double soumission identique à la création (sans expected_revision) : aucun doublon ni crash.
    - Soumission avec expected_revision obsolète : HTTP 409 Conflict sans écrasement silencieux.
    """
    client = env_33c_t2["client_for"](env_33c_t2["steward_lead_a"])
    visit = env_33c_t2["visit_a"]
    payload = {
        "severity": ObservationSeverity.RAS,
        "note": "Drainage conforme autour de la fondation.",
        "visibility": VisibilityLevel.OWNER_VISIBLE,
    }

    r1 = client.post(f"/visits/{visit.id}/points/C02/save/", data=payload)
    r2 = client.post(f"/visits/{visit.id}/points/C02/save/", data=payload)
    assert r1.status_code == 200
    assert r2.status_code == 200
    assert Observation.objects.filter(visit=visit, inspection_point__code="C02").count() == 1

    # Mise à jour légitime rév. 1 -> rév. 2
    obs = Observation.objects.get(visit=visit, inspection_point__code="C02")
    ok_update = client.post(
        f"/visits/{visit.id}/points/C02/save/",
        data={
            "expected_revision": "1",
            "severity": ObservationSeverity.INDICE,
            "note": "Flache mineure côté ouest.",
            "visibility": VisibilityLevel.OWNER_VISIBLE,
        },
    )
    assert ok_update.status_code == 200
    obs.refresh_from_db()
    assert obs.revision == 2

    # Conflit de concurrence : tentative avec expected_revision=1 obsolète -> 409 sans écrasement
    conflict = client.post(
        f"/visits/{visit.id}/points/C02/save/",
        data={
            "expected_revision": "1",
            "severity": ObservationSeverity.RAS,
            "note": "Écrasement concurrent interdit",
            "visibility": VisibilityLevel.OWNER_VISIBLE,
        },
    )
    assert conflict.status_code == 409
    assert "conflit" in conflict.content.decode("utf-8").lower()
    obs.refresh_from_db()
    assert obs.revision == 2
    assert obs.note == "Flache mineure côté ouest."


@pytest.mark.django_db
def test_adhoc_observation_create_edit_and_domain_invariants(env_33c_t2):
    """
    Observations ponctuelles hors code de grille BSI :
    - Création rattachée à un équipement/espace/composante (inspection_point=None).
    - Rejet HTTP 422 si NOT_INSPECTED, si aucune cible patrimoniale, ou si cible d'une autre propriété.
    - Modification ultérieure contrôlée par expected_revision (200 / 409).
    """
    client = env_33c_t2["client_for"](env_33c_t2["steward_lead_a"])
    visit = env_33c_t2["visit_a"]
    eq_a = env_33c_t2["equipment_a"]
    eq_b = env_33c_t2["equipment_b"]

    # Rejet NOT_INSPECTED sur ponctuelle
    bad_sev = client.post(
        f"/visits/{visit.id}/observations/adhoc/",
        data={
            "title": "Test interdit",
            "severity": ObservationSeverity.NOT_INSPECTED,
            "equipment": str(eq_a.id),
            "visibility": VisibilityLevel.OWNER_VISIBLE,
        },
    )
    assert bad_sev.status_code == 422

    # Rejet sans aucune cible (ni space, ni component, ni equipment)
    no_target = client.post(
        f"/visits/{visit.id}/observations/adhoc/",
        data={
            "title": "Constat orphelin",
            "severity": ObservationSeverity.INDICE,
            "visibility": VisibilityLevel.OWNER_VISIBLE,
        },
    )
    assert no_target.status_code == 422

    # Rejet cible appartenant à la propriété B (anti-IDOR / intégrité inter-propriété)
    cross_prop = client.post(
        f"/visits/{visit.id}/observations/adhoc/",
        data={
            "title": "Constat cross-propriété",
            "severity": ObservationSeverity.DEFECT,
            "equipment": str(eq_b.id),
            "visibility": VisibilityLevel.OWNER_VISIBLE,
        },
    )
    assert cross_prop.status_code == 422

    # Création ponctuelle valide
    ok_resp = client.post(
        f"/visits/{visit.id}/observations/adhoc/",
        data={
            "title": "Fuite soupape chauffe-eau",
            "severity": ObservationSeverity.SAFETY,
            "equipment": str(eq_a.id),
            "note": "Goutte-à-goutte continu sous la soupape de surpression.",
            "recommendation": "Appeler le plombier rapidement.",
            "internal_note": "SECRET-ADHOC-PLOMBIER",
            "visibility": VisibilityLevel.OWNER_VISIBLE,
        },
    )
    assert ok_resp.status_code == 200
    obs = Observation.objects.get(visit=visit, inspection_point__isnull=True)
    assert obs.title == "Fuite soupape chauffe-eau"
    assert obs.severity == ObservationSeverity.SAFETY
    assert obs.equipment_id == eq_a.id
    assert obs.internal_note == "SECRET-ADHOC-PLOMBIER"

    # Modification ponctuelle (rév. 1 -> rév. 2) puis conflit sur rév. 1
    edit_page = client.get(f"/visits/{visit.id}/observations/{obs.id}/edit/")
    assert edit_page.status_code == 200
    assert "Fuite soupape chauffe-eau" in edit_page.content.decode("utf-8")

    edit_ok = client.post(
        f"/visits/{visit.id}/observations/{obs.id}/edit/",
        data={
            "expected_revision": "1",
            "title": "Fuite soupape chauffe-eau (confirmée)",
            "severity": ObservationSeverity.DEFECT,
            "equipment": str(eq_a.id),
            "note": "Suintement léger sans danger immédiat.",
            "internal_note": "SECRET-ADHOC-MAJ",
            "visibility": VisibilityLevel.OWNER_VISIBLE,
        },
    )
    assert edit_ok.status_code == 200
    obs.refresh_from_db()
    assert obs.revision == 2
    assert obs.severity == ObservationSeverity.DEFECT

    edit_conflict = client.post(
        f"/visits/{visit.id}/observations/{obs.id}/edit/",
        data={
            "expected_revision": "1",
            "title": "Écrasement refusé",
            "severity": ObservationSeverity.RAS,
            "equipment": str(eq_a.id),
            "visibility": VisibilityLevel.OWNER_VISIBLE,
        },
    )
    assert edit_conflict.status_code == 409


@pytest.mark.django_db
def test_contextual_profile_d01_d13_update_in_visit_updates_modules_and_preserves_data(env_33c_t2):
    """
    Édition contextualisée du profil D01–D13 pendant la visite :
    - Active D01, D03, D07 (MVP actifs) + D04 (Vague 2 planifié).
    - Met à jour Property.active_feature_codes et rafraîchit Section D + barre de progression OOB.
    - La désactivation ultérieure d'un module ne détruit jamais une observation déjà saisie.
    """
    client = env_33c_t2["client_for"](env_33c_t2["steward_lead_a"])
    visit = env_33c_t2["visit_a"]
    prop = env_33c_t2["prop_a"]

    # Saisir une observation sur D01 avant modification du profil
    d01_point = InspectionPoint.objects.get(template=env_33c_t2["template"], code="D01")
    obs_d01 = create_observation(
        actor=env_33c_t2["steward_lead_a"],
        prop=prop,
        visit=visit,
        inspection_point=d01_point,
        severity=ObservationSeverity.RAS,
        note="Puits artésien conforme.",
    )

    resp = client.post(
        f"/visits/{visit.id}/profile/",
        data={"active_feature_codes": ["D01", "D03", "D04", "D07"]},
    )
    assert resp.status_code == 200
    html = resp.content.decode("utf-8")
    assert 'id="section-module-points"' in html
    assert 'id="visit-progress-bar"' in html
    assert "D03" in html
    assert "D07" in html

    prop.refresh_from_db()
    assert prop.active_feature_codes == ["D01", "D03", "D04", "D07"]

    # Désactivation de D01 : l'observation déjà saisie sur D01 reste préservée en base !
    resp_off = client.post(
        f"/visits/{visit.id}/profile/",
        data={"active_feature_codes": ["D03"]},
    )
    assert resp_off.status_code == 200
    assert Observation.objects.filter(pk=obs_d01.id).exists()


@pytest.mark.django_db
def test_previous_visit_n_minus_1_reference_is_historical_and_property_isolated(env_33c_t2):
    """
    Comparaison N-1 :
    - Affiche clairement le constat de la dernière visite validée sur la même propriété.
    - Ne présente JAMAIS une ancienne observation comme constat actuel (le point reste Non saisi).
    - N'expose JAMAIS les observations d'un brouillon ni d'une autre propriété.
    """
    lead_a = env_33c_t2["steward_lead_a"]
    lead_b = env_33c_t2["steward_lead_b"]
    prop_a = env_33c_t2["prop_a"]
    prop_b = env_33c_t2["prop_b"]
    template = env_33c_t2["template"]
    point_c01 = InspectionPoint.objects.get(template=template, code="C01")

    # Visite N-1 validée sur Propriété A
    v_prev = create_visit(
        actor=lead_a, prop=prop_a, visit_code="V-2025-PREV", template=template, visit_type=VisitType.BSI
    )
    v_prev = start_visit(actor=lead_a, visit=v_prev, visited_at=timezone.now() - timedelta(days=180))
    create_observation(
        actor=lead_a,
        prop=prop_a,
        visit=v_prev,
        inspection_point=point_c01,
        severity=ObservationSeverity.INDICE,
        note="Fissure légère façade sud en 2025.",
        internal_note="NOTE-INTERNE-PREV-2025",
    )
    v_prev = submit_visit_for_review(actor=lead_a, visit=v_prev)
    validate_and_publish_visit(actor=lead_a, visit=v_prev)

    # Autre visite brouillon sur Propriété A (NE DOIT PAS apparaître en N-1)
    v_draft = create_visit(actor=lead_a, prop=prop_a, visit_code="V-DRAFT-NOISE", template=template)
    v_draft = start_visit(actor=lead_a, visit=v_draft)
    create_observation(
        actor=lead_a,
        prop=prop_a,
        visit=v_draft,
        inspection_point=point_c01,
        severity=ObservationSeverity.SAFETY,
        note="BROUILLON-NON-VALIDE-NE-PAS-AFFICHER",
    )

    # Visite validée sur Propriété B (NE DOIT JAMAIS fuiter vers Propriété A)
    v_b = create_visit(actor=lead_b, prop=prop_b, visit_code="V-BETA-2025", template=template)
    v_b = start_visit(actor=lead_b, visit=v_b)
    create_observation(
        actor=lead_b,
        prop=prop_b,
        visit=v_b,
        inspection_point=point_c01,
        severity=ObservationSeverity.SAFETY,
        note="ALERTE-PROPRIETE-B-ISOLATION",
    )
    v_b = submit_visit_for_review(actor=lead_b, visit=v_b)
    validate_and_publish_visit(actor=lead_b, visit=v_b)

    # Visite courante V-T2-001 (0 observation saisie aujourd'hui)
    client = env_33c_t2["client_for"](lead_a)
    visit_now = env_33c_t2["visit_a"]
    point_resp = client.get(f"/visits/{visit_now.id}/points/C01/")
    assert point_resp.status_code == 200
    html = point_resp.content.decode("utf-8")

    assert "V-2025-PREV" in html
    assert "Fissure légère façade sud en 2025." in html
    assert "Visite précédente" in html
    assert "Non saisi" in html
    assert "BROUILLON-NON-VALIDE-NE-PAS-AFFICHER" not in html
    assert "ALERTE-PROPRIETE-B-ISOLATION" not in html
    # Aucune observation artificielle créée sur la visite courante
    assert not Observation.objects.filter(visit=visit_now, inspection_point=point_c01).exists()


@pytest.mark.django_db
def test_permissions_anti_idor_locked_visit_internal_confidentiality_and_csrf(env_33c_t2):
    """
    - Owner, Occupant, Contractor, Steward B : 403 sur tous les endpoints T2.
    - STEWARD_SUPPORT (PERM_CONDUCT_VISIT + PERM_EDIT_PROPERTY) : autorisé à saisir.
    - Visite VALIDATED_SHARED : écriture observations et profil via visite refusée (409/422).
    - Après publication : le Propriétaire ne voit JAMAIS internal_note ni observation INTERNAL_ONLY.
    - Protection CSRF stricte active sur tous les POST T2.
    """
    visit = env_33c_t2["visit_a"]
    lead_a = env_33c_t2["steward_lead_a"]
    support_client = env_33c_t2["client_for"](env_33c_t2["steward_support_a"])
    owner_client = env_33c_t2["client_for"](env_33c_t2["owner_a"])
    occupant_client = env_33c_t2["client_for"](env_33c_t2["occupant_a"])
    contractor_client = env_33c_t2["client_for"](env_33c_t2["contractor_a"])
    steward_b_client = env_33c_t2["client_for"](env_33c_t2["steward_lead_b"])

    # STEWARD_SUPPORT saisit une observation client + note interne + une observation INTERNAL_ONLY
    s_resp = support_client.post(
        f"/visits/{visit.id}/points/C01/save/",
        data={
            "severity": ObservationSeverity.INDICE,
            "note": "Constat visible propriétaire C01.",
            "internal_note": "CONFIDENTIEL-SUPPORT-NE-JAMAIS-EXPOSER",
            "visibility": VisibilityLevel.OWNER_VISIBLE,
        },
    )
    assert s_resp.status_code == 200
    obs_c01 = Observation.objects.get(visit=visit, inspection_point__code="C01")

    int_resp = support_client.post(
        f"/visits/{visit.id}/points/C02/save/",
        data={
            "severity": ObservationSeverity.DEFECT,
            "note": "OBSERVATION-STRICTEMENT-INTERNE-C02",
            "visibility": VisibilityLevel.INTERNAL_ONLY,
        },
    )
    assert int_resp.status_code == 200

    # Profils non habilités bloqués 403 partout
    for forbidden in (owner_client, occupant_client, contractor_client, steward_b_client):
        assert forbidden.get(f"/visits/{visit.id}/points/C01/").status_code == 403
        assert (
            forbidden.post(
                f"/visits/{visit.id}/points/C01/save/",
                data={"severity": ObservationSeverity.RAS},
            ).status_code
            == 403
        )
        assert (
            forbidden.post(
                f"/visits/{visit.id}/observations/adhoc/",
                data={
                    "title": "Hack",
                    "severity": ObservationSeverity.RAS,
                    "equipment": str(env_33c_t2["equipment_a"].id),
                },
            ).status_code
            == 403
        )
        assert (
            forbidden.post(
                f"/visits/{visit.id}/observations/{obs_c01.id}/edit/",
                data={"expected_revision": "1", "severity": ObservationSeverity.RAS},
            ).status_code
            == 403
        )
        assert (
            forbidden.post(
                f"/visits/{visit.id}/profile/",
                data={"active_feature_codes": ["D01"]},
            ).status_code
            == 403
        )

    # CSRF vérifié strictement
    csrf_client = Client(enforce_csrf_checks=True)
    csrf_client.force_login(lead_a)
    for url in (
        f"/visits/{visit.id}/points/C01/save/",
        f"/visits/{visit.id}/observations/adhoc/",
        f"/visits/{visit.id}/observations/{obs_c01.id}/edit/",
        f"/visits/{visit.id}/profile/",
    ):
        assert csrf_client.post(url, data={}).status_code == 403

    # Publication -> verrouillage écriture + confidentialité stricte côté Propriétaire
    visit = submit_visit_for_review(actor=lead_a, visit=visit)
    visit = validate_and_publish_visit(actor=lead_a, visit=visit)

    lead_client = env_33c_t2["client_for"](lead_a)
    assert (
        lead_client.post(
            f"/visits/{visit.id}/points/C01/save/",
            data={"expected_revision": "1", "severity": ObservationSeverity.RAS},
        ).status_code
        in {409, 422}
    )
    assert (
        lead_client.post(
            f"/visits/{visit.id}/observations/adhoc/",
            data={
                "title": "Interdit post-validation",
                "severity": ObservationSeverity.RAS,
                "equipment": str(env_33c_t2["equipment_a"].id),
            },
        ).status_code
        in {409, 422}
    )
    assert (
        lead_client.post(
            f"/visits/{visit.id}/profile/",
            data={"active_feature_codes": ["D01", "D02"]},
        ).status_code
        in {409, 422}
    )

    owner_report = owner_client.get(f"/visits/{visit.id}/")
    assert owner_report.status_code == 200
    owner_html = owner_report.content.decode("utf-8")
    assert "Constat visible propriétaire C01." in owner_html
    assert "CONFIDENTIEL-SUPPORT-NE-JAMAIS-EXPOSER" not in owner_html
    assert "OBSERVATION-STRICTEMENT-INTERNE-C02" not in owner_html
