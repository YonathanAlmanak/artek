"""Tests TDD Cycle 2.4 — Écran 2 (Propriété), onglets HTMX, variantes par rôle et anti-manipulation POST."""

import pytest
from django.urls import reverse

from apps.accounts.models import PropertyMembership, User
from apps.accounts.services import seed_pilot_dossier
from apps.core.models import GlobalRole, RoleCode, VisibilityLevel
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
from apps.properties.services import create_building, create_space
from apps.timeline.models import ActivityEventType, ActivityLog
from apps.timeline.services import record_activity

PILOT_PASSWORD = "ArtecPilote2026!"


@pytest.fixture
def screen2_env(db):
    """Deux propriétés isolées avec rôles Intendant, Propriétaire, Occupant et Fournisseur."""
    pilot = seed_pilot_dossier(default_password=PILOT_PASSWORD)
    roles = pilot["roles"]
    prop_a = pilot["property"]
    steward = pilot["steward"]

    prop_a.internal_notes = "CONFIDENTIEL ARTEFACT — NE PAS EXPOSER"
    prop_a.access_instructions = "Boîte à clé 4821 derrière cabanon"
    prop_a.save()

    occupant = User.objects.create_user(
        email="occupant.c24@pilot.artec.local",
        password=PILOT_PASSWORD,
        first_name="Marc",
        last_name="Lavoie",
        global_role=GlobalRole.OWNER,
    )
    PropertyMembership.objects.create(
        user=occupant,
        property=prop_a,
        role=roles[RoleCode.OCCUPANT_READONLY],
    )

    other_steward = User.objects.create_user(
        email="claire.steward.c24@artec.local",
        password=PILOT_PASSWORD,
        first_name="Claire",
        last_name="Martin",
        global_role=GlobalRole.STEWARD,
    )
    prop_b = Property.objects.create(
        reference_code="P-0002-sutton-c24",
        name="Domaine de Sutton",
        address_line1="42 rang des Érables",
        municipality="Sutton",
        internal_notes="CONFIDENTIEL SUTTON",
    )
    PropertyMembership.objects.create(
        user=other_steward, property=prop_b, role=roles[RoleCode.STEWARD_LEAD]
    )
    house_b = create_building(
        actor=other_steward, prop=prop_b, name="Maison Sutton", building_type=BuildingType.MAIN_HOUSE
    )
    space_b = create_space(
        actor=other_steward,
        prop=prop_b,
        building=house_b,
        name="Sous-sol Sutton",
        space_type=SpaceType.BASEMENT,
    )

    # Seed chronologie mixte (interne + propriétaire) sur prop_a
    record_activity(
        prop=prop_a,
        actor=steward,
        event_type=ActivityEventType.PROPERTY_CREATED,
        target_object=prop_a,
        summary="Dossier patrimonial ouvert pour prise en charge",
        visibility=VisibilityLevel.OWNER_VISIBLE,
    )
    record_activity(
        prop=prop_a,
        actor=steward,
        event_type=ActivityEventType.OBSERVATION_FLAGGED,
        target_object=prop_a,
        summary="NOTE INTERNE TIMELINE SECRET",
        visibility=VisibilityLevel.INTERNAL_ONLY,
    )

    return {
        **pilot,
        "occupant": occupant,
        "other_steward": other_steward,
        "prop_b": prop_b,
        "house_b": house_b,
        "space_b": space_b,
    }


def test_steward_can_navigate_all_htmx_tabs_and_mutate_dossier(client, screen2_env):
    prop_a = screen2_env["property"]
    assert client.login(email=screen2_env["steward"].email, password=PILOT_PASSWORD)

    # 1. Chargement de l'écran complet + onglets HTMX
    for tab in ("portrait", "structures", "components", "equipments", "profile", "timeline", "internal_notes"):
        resp = client.get(
            reverse("properties:tab", args=[prop_a.id, tab]),
            HTTP_HX_REQUEST="true",
        )
        assert resp.status_code == 200

    # 2. Ajout d'un bâtiment puis d'un espace, d'une composante et d'un équipement via POST HTMX
    resp_b = client.post(
        reverse("properties:building-add", args=[prop_a.id]),
        {
            "name": "Résidence principale",
            "building_type": BuildingType.MAIN_HOUSE,
            "year_built": 1978,
            "floors_count": 2,
            "has_crawlspace": "on",
        },
        HTTP_HX_REQUEST="true",
    )
    assert resp_b.status_code == 200
    building = Building.objects.get(property=prop_a, name="Résidence principale")

    resp_s = client.post(
        reverse("properties:space-add", args=[prop_a.id]),
        {
            "building": str(building.id),
            "name": "Vide sanitaire",
            "space_type": SpaceType.CRAWLSPACE,
            "floor_level": "SOUS-SOL",
        },
        HTTP_HX_REQUEST="true",
    )
    assert resp_s.status_code == 200
    space = Space.objects.get(property=prop_a, name="Vide sanitaire")

    resp_c = client.post(
        reverse("properties:component-add", args=[prop_a.id]),
        {
            "building": str(building.id),
            "space": str(space.id),
            "category": ComponentCategory.FOUNDATION,
            "name": "Fondation béton coulé",
            "linked_point_code": "C10",
            "condition_status": "GOOD",
        },
        HTTP_HX_REQUEST="true",
    )
    assert resp_c.status_code == 200
    assert Component.objects.filter(property=prop_a, name="Fondation béton coulé").exists()

    resp_e = client.post(
        reverse("properties:equipment-add", args=[prop_a.id]),
        {
            "building": str(building.id),
            "space": str(space.id),
            "category": EquipmentCategory.WATER_HEATER,
            "name": "Chauffe-eau 60 gal",
            "manufacturer": "Giant",
            "operational_status": "OPERATIONAL",
        },
        HTTP_HX_REQUEST="true",
    )
    assert resp_e.status_code == 200
    assert Equipment.objects.filter(property=prop_a, name="Chauffe-eau 60 gal").exists()

    # 3. Mise à jour du profil technique D01-D13 (6 MVP + 7 Vague 2)
    resp_p = client.post(
        reverse("properties:profile-update", args=[prop_a.id]),
        {"active_feature_codes": ["D01", "D02", "D07", "D10"]},
        HTTP_HX_REQUEST="true",
    )
    assert resp_p.status_code == 200
    prop_a.refresh_from_db()
    assert prop_a.active_feature_codes == ["D01", "D02", "D07", "D10"]

    # 4. Mise à jour des notes internes (réservé intendant)
    resp_n = client.post(
        reverse("properties:internal-notes", args=[prop_a.id]),
        {"internal_notes": "Nouvelle note confidentielle Artefact"},
        HTTP_HX_REQUEST="true",
    )
    assert resp_n.status_code == 200
    prop_a.refresh_from_db()
    assert prop_a.internal_notes == "Nouvelle note confidentielle Artefact"

    # 5. La chronologie intendant voit à la fois les événements OWNER_VISIBLE et INTERNAL_ONLY
    resp_t = client.get(
        reverse("properties:tab", args=[prop_a.id, "timeline"]),
        HTTP_HX_REQUEST="true",
    )
    timeline_html = resp_t.content.decode()
    assert "Dossier patrimonial ouvert pour prise en charge" in timeline_html
    assert "NOTE INTERNE TIMELINE SECRET" in timeline_html
    assert ActivityLog.objects.filter(property=prop_a, event_type=ActivityEventType.BUILDING_ADDED).exists()


def test_owner_sees_filtered_tabs_can_edit_own_story_only_and_is_blocked_from_steward_endpoints(
    client, screen2_env
):
    prop_a = screen2_env["property"]
    assert client.login(email=screen2_env["owner"].email, password=PILOT_PASSWORD)

    # 1. Onglets consultables par le propriétaire (sans fuite interne)
    detail_html = client.get(reverse("properties:detail", args=[prop_a.id])).content.decode()
    assert "CONFIDENTIEL ARTEFACT" not in detail_html
    assert "Notes internes" not in detail_html

    timeline_resp = client.get(
        reverse("properties:tab", args=[prop_a.id, "timeline"]),
        HTTP_HX_REQUEST="true",
    )
    assert timeline_resp.status_code == 200
    timeline_html = timeline_resp.content.decode()
    assert "Dossier patrimonial ouvert pour prise en charge" in timeline_html
    assert "NOTE INTERNE TIMELINE SECRET" not in timeline_html

    # 2. Onglet internal_notes bloqué en GET (403) et POST (403)
    assert client.get(reverse("properties:tab", args=[prop_a.id, "internal_notes"])).status_code == 403
    assert (
        client.post(
            reverse("properties:internal-notes", args=[prop_a.id]),
            {"internal_notes": "Piratage"},
        ).status_code
        == 403
    )

    # 3. Le propriétaire peut compléter son histoire & rêves, SANS pouvoir injecter internal_notes/access_instructions
    story_resp = client.post(
        reverse("properties:story-update", args=[prop_a.id]),
        {
            "story_roots": "Maison construite par notre grand-père en 1978.",
            "owner_dreams_projects": "Aménager une véranda trois saisons.",
            "internal_notes": "TENTATIVE INJECTION MASS ASSIGNMENT",
            "access_instructions": "TENTATIVE MODIF ACCES",
        },
        HTTP_HX_REQUEST="true",
    )
    assert story_resp.status_code == 200
    prop_a.refresh_from_db()
    assert prop_a.story_roots == "Maison construite par notre grand-père en 1978."
    assert prop_a.owner_dreams_projects == "Aménager une véranda trois saisons."
    assert prop_a.internal_notes == "CONFIDENTIEL ARTEFACT — NE PAS EXPOSER"
    assert prop_a.access_instructions == "Boîte à clé 4821 derrière cabanon"

    # 4. Toutes les mutations structurelles réservées à l'intendant renvoient 403 au propriétaire
    for url in (
        reverse("properties:building-add", args=[prop_a.id]),
        reverse("properties:space-add", args=[prop_a.id]),
        reverse("properties:component-add", args=[prop_a.id]),
        reverse("properties:equipment-add", args=[prop_a.id]),
        reverse("properties:profile-update", args=[prop_a.id]),
    ):
        assert client.post(url, {"name": "Test"}).status_code == 403


def test_occupant_readonly_cannot_edit_story_and_contractor_blocked_everywhere(client, screen2_env):
    prop_a = screen2_env["property"]

    # Occupant lecture seule : peut voir l'onglet portrait, mais ne peut pas éditer l'histoire (403)
    assert client.login(email=screen2_env["occupant"].email, password=PILOT_PASSWORD)
    assert client.get(reverse("properties:tab", args=[prop_a.id, "portrait"])).status_code == 200
    assert (
        client.post(
            reverse("properties:story-update", args=[prop_a.id]),
            {"story_roots": "Tentative occupant"},
        ).status_code
        == 403
    )

    # Fournisseur : 403 sur TOUS les onglets et endpoints de l'Écran 2
    client.logout()
    assert client.login(email=screen2_env["contractor"].email, password=PILOT_PASSWORD)
    for tab in ("portrait", "structures", "components", "equipments", "profile", "timeline", "internal_notes"):
        assert client.get(reverse("properties:tab", args=[prop_a.id, tab])).status_code == 403
    assert (
        client.post(
            reverse("properties:story-update", args=[prop_a.id]),
            {"story_roots": "Tentative fournisseur"},
        ).status_code
        == 403
    )


def test_direct_http_post_manipulation_cannot_link_cross_property_building_or_space(client, screen2_env):
    """
    Test de précaution Phase 2 : manipulation directe d'une requête POST sur prop_a
    en injectant l'UUID d'un Building ou d'un Space appartenant à prop_b.
    """
    prop_a = screen2_env["property"]
    house_b = screen2_env["house_b"]
    space_b = screen2_env["space_b"]

    assert client.login(email=screen2_env["steward"].email, password=PILOT_PASSWORD)

    # 1. POST /spaces/add/ sur prop_a avec building_id de prop_b -> rejeté, rien créé
    resp_space = client.post(
        reverse("properties:space-add", args=[prop_a.id]),
        {
            "building": str(house_b.id),
            "name": "Espace injecté",
            "space_type": SpaceType.INTERIOR_ROOM,
        },
        HTTP_HX_REQUEST="true",
    )
    assert resp_space.status_code == 422
    assert not Space.objects.filter(property=prop_a, name="Espace injecté").exists()

    # 2. POST /components/add/ sur prop_a avec building_id ou space_id de prop_b -> rejeté
    resp_comp = client.post(
        reverse("properties:component-add", args=[prop_a.id]),
        {
            "building": str(house_b.id),
            "space": str(space_b.id),
            "category": ComponentCategory.ROOFING,
            "name": "Toiture injectée",
            "condition_status": "GOOD",
        },
        HTTP_HX_REQUEST="true",
    )
    assert resp_comp.status_code == 422
    assert not Component.objects.filter(property=prop_a, name="Toiture injectée").exists()

    # 3. POST /equipments/add/ sur prop_a avec space_id de prop_b -> rejeté
    resp_eq = client.post(
        reverse("properties:equipment-add", args=[prop_a.id]),
        {
            "space": str(space_b.id),
            "category": EquipmentCategory.WATER_HEATER,
            "name": "Chauffe-eau injecté",
            "operational_status": "OPERATIONAL",
        },
        HTTP_HX_REQUEST="true",
    )
    assert resp_eq.status_code == 422
    assert not Equipment.objects.filter(property=prop_a, name="Chauffe-eau injecté").exists()
