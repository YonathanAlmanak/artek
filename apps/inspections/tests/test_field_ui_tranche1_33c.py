"""Tests TDD comportementaux — Cycle 3.3C, Tranche 1 : Navigation mobile, Accueil opérationnel, Fiche Propriété et Démarrage/Reprise BSI."""

import uuid

import pytest
from django.test import Client

from apps.accounts.models import PropertyMembership, User
from apps.accounts.services import seed_default_roles
from apps.core.models import GlobalRole, RoleCode
from apps.inspections.models import Visit, VisitStatus, VisitType
from apps.inspections.services import (
    create_visit,
    reopen_visit_for_correction,
    seed_artec_standard_template,
    start_visit,
    submit_visit_for_review,
    update_visit_content,
    validate_and_publish_visit,
)
from apps.properties.models import BuildingType, Property, PropertyStatus
from apps.properties.services import update_property_internal_notes
from apps.timeline.models import ActivityEventType, ActivityLog


@pytest.fixture
def env_33c_t1(db):
    """Environnement isolé Tranche 1 (2 propriétés, 5 rôles, aucune donnée pilote touchée)."""
    roles = seed_default_roles()
    template = seed_artec_standard_template()

    steward_lead_a = User.objects.create_user(
        email="lead.a.33c@test.local",
        password="Password33C!Strong",
        first_name="Yonathan",
        last_name="Intendant",
        global_role=GlobalRole.STEWARD,
    )
    steward_support_a = User.objects.create_user(
        email="support.a.33c@test.local",
        password="Password33C!Strong",
        first_name="Alex",
        last_name="Support",
        global_role=GlobalRole.STEWARD,
    )
    owner_a = User.objects.create_user(
        email="owner.a.33c@test.local",
        password="Password33C!Strong",
        first_name="Camille",
        last_name="Proprietaire",
        global_role=GlobalRole.OWNER,
    )
    occupant_a = User.objects.create_user(
        email="occupant.a.33c@test.local",
        password="Password33C!Strong",
        first_name="Marc",
        last_name="Occupant",
        global_role=GlobalRole.OWNER,
    )
    contractor_a = User.objects.create_user(
        email="contractor.a.33c@test.local",
        password="Password33C!Strong",
        first_name="Luc",
        last_name="Fournisseur",
        global_role=GlobalRole.CONTRACTOR,
    )
    steward_lead_b = User.objects.create_user(
        email="lead.b.33c@test.local",
        password="Password33C!Strong",
        first_name="Sophie",
        last_name="Beta",
        global_role=GlobalRole.STEWARD,
    )

    prop_a = Property.objects.create(
        reference_code="P-33C-ALPHA",
        name="Chalet Alpha 33C",
        municipality="Rawdon",
        address_line1="10 chemin des Pins",
        status=PropertyStatus.ONBOARDING,
        active_feature_codes=["D01", "D02"],
    )
    prop_b = Property.objects.create(
        reference_code="P-33C-BETA",
        name="Maison Beta 33C",
        municipality="Sutton",
        address_line1="25 rue Principale",
        status=PropertyStatus.ACTIVE,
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

    def _client_for(user: User | None) -> Client:
        c = Client()
        if user is not None:
            c.force_login(user)
        return c

    return {
        "template": template,
        "prop_a": prop_a,
        "prop_b": prop_b,
        "steward_lead_a": steward_lead_a,
        "steward_support_a": steward_support_a,
        "owner_a": owner_a,
        "occupant_a": occupant_a,
        "contractor_a": contractor_a,
        "steward_lead_b": steward_lead_b,
        "client_for": _client_for,
    }


@pytest.mark.django_db
def test_mobile_navigation_and_steward_operational_home(env_33c_t1):
    """
    - L'intendant dispose d'une barre de navigation mobile dédiée (Accueil, Propriétés, Visites)
      et d'un bloc opérationnel 'À traiter maintenant' signalant un bien ONBOARDING sans BSI.
    - Le fournisseur ne voit jamais les liens Propriétés ni Visites dans la navigation.
    """
    steward_client = env_33c_t1["client_for"](env_33c_t1["steward_lead_a"])
    contractor_client = env_33c_t1["client_for"](env_33c_t1["contractor_a"])
    prop_a = env_33c_t1["prop_a"]

    resp = steward_client.get("/")
    assert resp.status_code == 200
    html = resp.content.decode("utf-8")

    # Navigation mobile inférieure présente + lien /visits/
    assert 'id="mobile-bottom-nav"' in html
    assert 'href="/visits/"' in html
    # Bloc opérationnel et accès direct au démarrage BSI pour le bien en ONBOARDING
    assert "À traiter maintenant" in html
    assert f"/properties/{prop_a.id}/visits/new/" in html
    assert "Lancer le BSI" in html

    # Fournisseur : aucune exposition des liens Propriétés / Visites
    contractor_resp = contractor_client.get("/")
    assert contractor_resp.status_code == 200
    contractor_html = contractor_resp.content.decode("utf-8")
    assert 'href="/visits/"' not in contractor_html
    assert 'href="/properties/"' not in contractor_html


@pytest.mark.django_db
def test_property_detail_direct_bsi_cta_and_visits_htmx_tab(env_33c_t1):
    """
    - Sur la fiche propriété, l'intendant voit le CTA direct 'Lancer le BSI', l'onglet HTMX
      'Visites & BSI' (avec hx-push-url) et le compteur Visites.
    - Le propriétaire voit 'Rapports de visite', aucun bouton de création de visite, et aucun
      brouillon non publié dans l'onglet visits.
    """
    steward_client = env_33c_t1["client_for"](env_33c_t1["steward_lead_a"])
    owner_client = env_33c_t1["client_for"](env_33c_t1["owner_a"])
    prop_a = env_33c_t1["prop_a"]

    detail_resp = steward_client.get(f"/properties/{prop_a.id}/")
    assert detail_resp.status_code == 200
    detail_html = detail_resp.content.decode("utf-8")
    assert f"/properties/{prop_a.id}/visits/new/" in detail_html
    assert "Lancer le BSI" in detail_html
    assert f"/properties/{prop_a.id}/tabs/visits/" in detail_html
    assert "hx-push-url" in detail_html
    assert "Visites &amp; BSI" in detail_html or "Visites & BSI" in detail_html

    tab_resp = steward_client.get(f"/properties/{prop_a.id}/tabs/visits/")
    assert tab_resp.status_code == 200
    assert "Lancer le BSI" in tab_resp.content.decode("utf-8")

    # Création d'une visite brouillon : invisible pour le propriétaire dans l'onglet
    draft_visit = create_visit(
        actor=env_33c_t1["steward_lead_a"],
        prop=prop_a,
        visit_code="V-DRAFT-33C",
        template=env_33c_t1["template"],
        visit_type=VisitType.BSI,
    )
    owner_detail = owner_client.get(f"/properties/{prop_a.id}/")
    assert owner_detail.status_code == 200
    owner_html = owner_detail.content.decode("utf-8")
    assert "Rapports de visite" in owner_html
    assert f"/properties/{prop_a.id}/visits/new/" not in owner_html

    owner_tab = owner_client.get(f"/properties/{prop_a.id}/tabs/visits/")
    assert owner_tab.status_code == 200
    assert draft_visit.visit_code not in owner_tab.content.decode("utf-8")


@pytest.mark.django_db
def test_create_and_start_bsi_visit_via_http_preserves_onboarding_status(env_33c_t1):
    """
    Création et démarrage immédiat d'une visite BSI via HTTP :
    - Pré-sélectionne BSI sur une propriété ONBOARDING.
    - Passe la visite en IN_PROGRESS et redirige vers /visits/<uuid>/.
    - Journalise VISIT_CREATED + VISIT_STARTED (INTERNAL_ONLY).
    - NE PASSE JAMAIS Property.status de ONBOARDING à ACTIVE lors de la création/démarrage.
    - Affiche sur /visits/<uuid>/ le contexte permanent et les points applicables (23 CORE + D01/D02).
    """
    steward_client = env_33c_t1["client_for"](env_33c_t1["steward_lead_a"])
    prop_a = env_33c_t1["prop_a"]

    form_resp = steward_client.get(f"/properties/{prop_a.id}/visits/new/")
    assert form_resp.status_code == 200
    form_html = form_resp.content.decode("utf-8")
    assert prop_a.name in form_html
    assert 'value="BSI"' in form_html

    post_resp = steward_client.post(
        f"/properties/{prop_a.id}/visits/new/",
        data={
            "visit_type": VisitType.BSI,
            "visit_code": "V-BSI-001",
            "weather_conditions": "Ciel clair, -4 C",
            "start_immediately": "on",
        },
    )
    assert post_resp.status_code == 302
    visit = Visit.objects.get(property=prop_a, visit_code="V-BSI-001")
    assert post_resp["Location"] == f"/visits/{visit.id}/"
    assert visit.status == VisitStatus.IN_PROGRESS
    assert visit.visit_type == VisitType.BSI

    # Règle métier absolue : la propriété reste ONBOARDING jusqu'à la validation/publication
    prop_a.refresh_from_db()
    assert prop_a.status == PropertyStatus.ONBOARDING

    assert ActivityLog.objects.filter(
        property=prop_a, event_type=ActivityEventType.VISIT_CREATED, target_object_id=visit.id
    ).exists()
    assert ActivityLog.objects.filter(
        property=prop_a, event_type=ActivityEventType.VISIT_STARTED, target_object_id=visit.id
    ).exists()

    # Page terrain de visite : contexte permanent + sections BSI + points C01 & D01/D02 actifs
    visit_resp = steward_client.get(f"/visits/{visit.id}/")
    assert visit_resp.status_code == 200
    visit_html = visit_resp.content.decode("utf-8")
    assert prop_a.name in visit_html
    assert "V-BSI-001" in visit_html
    assert "C01" in visit_html
    assert "D01" in visit_html
    assert "D02" in visit_html
    # D03 n'est pas actif sur prop_a -> ne doit pas être listé comme point applicable
    assert "D03 —" not in visit_html


@pytest.mark.django_db
def test_planned_visit_start_and_resume_flow_across_home_property_and_visits_list(env_33c_t1):
    """
    - Création d'une visite en statut PLANNED (sans démarrage immédiat), puis démarrage via POST /visits/<id>/start/.
    - Une fois IN_PROGRESS, l'Accueil, la fiche Propriété et /visits/ proposent 'Reprendre la visite'.
    """
    steward_client = env_33c_t1["client_for"](env_33c_t1["steward_lead_a"])
    prop_a = env_33c_t1["prop_a"]

    create_resp = steward_client.post(
        f"/properties/{prop_a.id}/visits/new/",
        data={
            "visit_type": VisitType.BSI,
            "visit_code": "",  # auto-généré
            "weather_conditions": "Nuageux",
        },
    )
    assert create_resp.status_code == 302
    visit = Visit.objects.get(property=prop_a)
    assert visit.visit_code.startswith("V-")
    assert visit.status == VisitStatus.PLANNED

    # Page visite PLANNED propose le bouton Démarrer
    planned_html = steward_client.get(f"/visits/{visit.id}/").content.decode("utf-8")
    assert f"/visits/{visit.id}/start/" in planned_html

    # Démarrage contrôlé POST /visits/<id>/start/
    start_resp = steward_client.post(f"/visits/{visit.id}/start/")
    assert start_resp.status_code == 302
    assert start_resp["Location"] == f"/visits/{visit.id}/"
    visit.refresh_from_db()
    assert visit.status == VisitStatus.IN_PROGRESS

    # Reprise immédiate depuis l'Accueil, la fiche Propriété et /visits/
    home_html = steward_client.get("/").content.decode("utf-8")
    assert f"/visits/{visit.id}/" in home_html
    assert "Reprendre" in home_html

    prop_html = steward_client.get(f"/properties/{prop_a.id}/").content.decode("utf-8")
    assert f"/visits/{visit.id}/" in prop_html
    assert "Reprendre la visite" in prop_html

    list_resp = steward_client.get("/visits/")
    assert list_resp.status_code == 200
    list_html = list_resp.content.decode("utf-8")
    assert visit.visit_code in list_html
    assert f"/visits/{visit.id}/" in list_html


@pytest.mark.django_db
def test_anti_idor_and_owner_published_isolation_on_visit_routes(env_33c_t1):
    """
    - Owner, Occupant, Contractor, Steward B : 403 sur création/démarrage de visite sur Propriété A.
    - Contractor : 403 sur /visits/ et /visits/<id>/.
    - Owner A : 403 sur une visite IN_PROGRESS ou TO_REVIEW, puis 200 après publication sans
      aucune fuite de internal_notes.
    - Steward B : 403 sur /visits/<visit_a>/ même après publication (anti-IDOR inter-propriété).
    """
    lead_a = env_33c_t1["steward_lead_a"]
    prop_a = env_33c_t1["prop_a"]
    owner_client = env_33c_t1["client_for"](env_33c_t1["owner_a"])
    occupant_client = env_33c_t1["client_for"](env_33c_t1["occupant_a"])
    contractor_client = env_33c_t1["client_for"](env_33c_t1["contractor_a"])
    steward_b_client = env_33c_t1["client_for"](env_33c_t1["steward_lead_b"])

    visit_a = create_visit(
        actor=lead_a,
        prop=prop_a,
        visit_code="V-SEC-001",
        template=env_33c_t1["template"],
        visit_type=VisitType.BSI,
    )

    for forbidden_client in (owner_client, occupant_client, contractor_client, steward_b_client):
        assert forbidden_client.get(f"/properties/{prop_a.id}/visits/new/").status_code == 403
        assert (
            forbidden_client.post(
                f"/properties/{prop_a.id}/visits/new/",
                data={"visit_type": VisitType.BSI, "visit_code": "V-HACK-1"},
            ).status_code
            == 403
        )
        assert forbidden_client.post(f"/visits/{visit_a.id}/start/").status_code == 403

    assert contractor_client.get("/visits/").status_code == 403
    assert contractor_client.get(f"/visits/{visit_a.id}/").status_code == 403

    # Démarrage + notes internes confidentielles -> Owner A bloqué 403
    visit_a = start_visit(actor=lead_a, visit=visit_a)
    visit_a = update_visit_content(
        actor=lead_a,
        visit=visit_a,
        expected_revision=visit_a.revision,
        owner_summary="Synthèse rassurante publiée pour le propriétaire.",
        positive_highlights="Toiture métallique en excellent état.",
        internal_notes="NOTE-INTERNE-CONFIDENTIELLE-33C",
    )
    assert owner_client.get(f"/visits/{visit_a.id}/").status_code == 403
    assert "V-SEC-001" not in owner_client.get("/visits/").content.decode("utf-8")

    # Soumission TO_REVIEW -> toujours 403 pour Owner A
    visit_a = submit_visit_for_review(actor=lead_a, visit=visit_a)
    assert owner_client.get(f"/visits/{visit_a.id}/").status_code == 403

    # Validation et publication -> Owner A obtient 200 sans aucune fuite des notes internes
    visit_a = validate_and_publish_visit(actor=lead_a, visit=visit_a)
    owner_visit_resp = owner_client.get(f"/visits/{visit_a.id}/")
    assert owner_visit_resp.status_code == 200
    owner_visit_html = owner_visit_resp.content.decode("utf-8")
    assert "Synthèse rassurante publiée pour le propriétaire." in owner_visit_html
    assert "Toiture métallique en excellent état." in owner_visit_html
    assert "NOTE-INTERNE-CONFIDENTIELLE-33C" not in owner_visit_html

    # Liste /visits/ côté propriétaire affiche la visite publiée
    assert "V-SEC-001" in owner_client.get("/visits/").content.decode("utf-8")

    # Réouverture en TO_REVIEW + brouillon non revalidé -> Owner A continue de lire uniquement le snapshot publié
    visit_a = reopen_visit_for_correction(
        actor=lead_a, visit=visit_a, reason="Correction mineure"
    )
    visit_a = update_visit_content(
        actor=lead_a,
        visit=visit_a,
        expected_revision=visit_a.revision,
        owner_summary="BROUILLON-CORRECTION-NON-PUBLIE",
    )
    reopened_owner_html = owner_client.get(f"/visits/{visit_a.id}/").content.decode("utf-8")
    assert "Synthèse rassurante publiée pour le propriétaire." in reopened_owner_html
    assert "BROUILLON-CORRECTION-NON-PUBLIE" not in reopened_owner_html
    assert "NOTE-INTERNE-CONFIDENTIELLE-33C" not in reopened_owner_html

    # Steward B toujours bloqué 403 même après publication (inter-propriété)
    assert steward_b_client.get(f"/visits/{visit_a.id}/").status_code == 403
    assert "V-SEC-001" not in steward_b_client.get("/visits/").content.decode("utf-8")


@pytest.mark.django_db
def test_owner_home_hides_internal_activity_and_inventory_add_updates_counters_oob(env_33c_t1):
    """
    - Sur l'Accueil, le propriétaire ne voit jamais les événements INTERNAL_ONLY (visite brouillon,
      notes internes), mais voit les événements OWNER_VISIBLE.
    - L'ajout d'un bâtiment via HTMX met à jour les compteurs de l'en-tête via hx-swap-oob.
    """
    steward_client = env_33c_t1["client_for"](env_33c_t1["steward_lead_a"])
    owner_client = env_33c_t1["client_for"](env_33c_t1["owner_a"])
    prop_a = env_33c_t1["prop_a"]

    update_property_internal_notes(
        actor=env_33c_t1["steward_lead_a"],
        prop=prop_a,
        internal_notes="Confidentiel agence",
    )
    create_visit(
        actor=env_33c_t1["steward_lead_a"],
        prop=prop_a,
        visit_code="V-INT-ONLY",
        template=env_33c_t1["template"],
    )

    add_resp = steward_client.post(
        f"/properties/{prop_a.id}/buildings/add/",
        data={"name": "Chalet principal", "building_type": BuildingType.MAIN_HOUSE},
    )
    assert add_resp.status_code == 200
    add_html = add_resp.content.decode("utf-8")
    assert 'id="property-quick-counters"' in add_html
    assert 'hx-swap-oob="true"' in add_html

    owner_home = owner_client.get("/")
    assert owner_home.status_code == 200
    owner_home_html = owner_home.content.decode("utf-8")
    assert "Chalet principal" in owner_home_html
    assert "V-INT-ONLY" not in owner_home_html
    assert "Notes internes Artefact" not in owner_home_html


@pytest.mark.django_db
def test_csrf_enforced_and_duplicate_visit_code_returns_422(env_33c_t1):
    """
    - Protection CSRF active sur création et démarrage de visite (403 sans jeton).
    - Un code visite déjà utilisé sur la même propriété retourne HTTP 422 propre.
    """
    prop_a = env_33c_t1["prop_a"]
    lead_a = env_33c_t1["steward_lead_a"]
    existing = create_visit(
        actor=lead_a,
        prop=prop_a,
        visit_code="V-DUP-001",
        template=env_33c_t1["template"],
    )

    # CSRF vérifié strictement
    csrf_client = Client(enforce_csrf_checks=True)
    csrf_client.force_login(lead_a)
    assert (
        csrf_client.post(
            f"/properties/{prop_a.id}/visits/new/",
            data={"visit_type": VisitType.BSI, "visit_code": "V-NO-CSRF"},
        ).status_code
        == 403
    )
    assert csrf_client.post(f"/visits/{existing.id}/start/").status_code == 403

    # Doublon visit_code -> HTTP 422 avec erreur lisible
    steward_client = env_33c_t1["client_for"](lead_a)
    dup_resp = steward_client.post(
        f"/properties/{prop_a.id}/visits/new/",
        data={"visit_type": VisitType.BSI, "visit_code": "V-DUP-001"},
    )
    assert dup_resp.status_code == 422
    assert Visit.objects.filter(property=prop_a, visit_code="V-DUP-001").count() == 1

    # UUID visite inconnu -> 404 propre
    assert steward_client.get(f"/visits/{uuid.uuid4()}/").status_code == 404
